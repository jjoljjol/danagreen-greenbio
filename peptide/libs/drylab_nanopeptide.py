"""나노펩타이드 재설계 모듈 (표준 라이브러리 전용).

workspace 나노펩타이드 설계철학을 인실리코 파이프라인으로 구현한다:
  - 활성코어 추출 (수용체 접촉 극대화 슬라이딩 윈도우)
  - Ac- / -NH2 말단 캡핑 (전하 중화 + 질량 보정)
  - 고리화 타당성 (헤드투테일 / Cys-Cys 이황화 / 조작 제안)
  - 분자량 상한(MW <= 2200 Da) 및 MPO 다중매개변수 점수

 ratified 규격 (사용자 지침, BKN-OB-D9 / BKN-AGA-D9 반영):
  - 상용 기본: 3~6-mer (500 Da Rule 최적화) — core_len 기본값 6
  - 최대 9-mer 예외 조항: 3D 기능적 구조(다중 표적 인터페이스 결합 및
    Cys-Cys 5.5A 가교 루프) 극대화 목적에 한해 명시적 지정으로 허용

3D 구조·반응성 유지 원칙: 코어 원자는 네이티브 공결정 좌표를 그대로
계승하므로 결합 포즈가 보존된다. 캡핑·고리화는 공유결합 토폴로지 주석과
질량/전하 보정으로 반영되며, 좌표 자체를 변형하지 않는다.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import drylab_docking

__all__ = [
    "extract_active_core",
    "apply_terminal_caps",
    "design_cyclization",
    "calculate_mw",
    "mpo_score",
    "redesign_peptide_target",
]

# 20종 표준 잔기 평균 잔류질량 (물 분자 제외분, Da)
RESIDUE_MASSES: Dict[str, float] = {
    "ALA": 71.08, "ARG": 156.19, "ASN": 114.10, "ASP": 115.09,
    "CYS": 103.14, "GLN": 128.13, "GLU": 129.12, "GLY": 57.05,
    "HIS": 137.14, "ILE": 113.16, "LEU": 113.16, "LYS": 128.17,
    "MET": 131.19, "PHE": 147.18, "PRO": 97.12, "SER": 87.08,
    "THR": 101.10, "TRP": 186.21, "TYR": 163.18, "VAL": 99.13,
    "AIB": 85.10,
}
DEFAULT_RESIDUE_MASS = 110.0
WATER_MASS = 18.015
AC_CAP_DELTA = 42.037  # N-아세틸화 (+C2H2O)
AMIDE_CAP_DELTA = -0.984  # C-아미드화 (-OH -> -NH2)
MW_LIMIT_DA = 2200.0
COMMERCIAL_CORE_MIN = 3  # 상용 기본 하한 (500 Da Rule 최적화)
COMMERCIAL_CORE_MAX = 6  # 상용 기본 상한
EXCEPTION_CORE_MAX = 9  # 3D 기능극대화 예외 조항 상한

HTT_NC_MAX = 7.0  # 헤드투테일 직접 아미드화 허용 N-C 거리 상한 (A)
DISULFIDE_CB_MIN = 3.0  # 이황화 CB-CB 적합 구간 (A)
DISULFIDE_CB_MAX = 7.5


def _residue_ids(peptide_atoms: List[Dict[str, Any]]) -> List[Tuple[str, str]]:
    seen: List[Tuple[str, str]] = []
    for a in peptide_atoms:
        key = (str(a.get("chain_id", "")), str(a.get("res_seq", "")))
        if key not in seen:
            seen.append(key)
    return seen


def _atoms_of(peptide_atoms: List[Dict[str, Any]], rid: Tuple[str, str]) -> List[Dict[str, Any]]:
    return [a for a in peptide_atoms
            if (str(a.get("chain_id", "")), str(a.get("res_seq", ""))) == rid]


def _coords(atoms: List[Dict[str, Any]]) -> List[List[float]]:
    return [[float(a["x"]), float(a["y"]), float(a["z"])] for a in atoms]


def _dist(p: Sequence[float], q: Sequence[float]) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(p, q)))


def extract_active_core(
    peptide_atoms: List[Dict[str, Any]],
    receptor_coords: Sequence[Sequence[float]],
    core_len: int = COMMERCIAL_CORE_MAX,
) -> Dict[str, Any]:
    """접촉수 극대화 슬라이딩 윈도우로 활성코어를 추출한다.

    core_len 기본값 6 (상용 3~6-mer). 7~9 지정은 3D 기능극대화
    예외 조항으로 허용된다.

    반환: {"sequence": [...3-letter...], "res_start": str, "res_end": str,
           "core_atoms": [...], "num_contacts": int, "num_clashes": int,
           "delta_g": float, "core_len": int}
    """
    if not peptide_atoms:
        raise ValueError("peptide_atoms must be non-empty")
    try:
        k = int(core_len)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid core_len: {core_len!r}") from exc
    rids = _residue_ids(peptide_atoms)
    if k <= 0 or k > len(rids):
        raise ValueError(f"core_len must be in [1, {len(rids)}] (got {core_len!r})")

    rec = [list(map(float, c)) for c in receptor_coords]
    best: Optional[Dict[str, Any]] = None
    for i in range(len(rids) - k + 1):
        window = rids[i:i + k]
        atoms = [a for rid in window for a in _atoms_of(peptide_atoms, rid)]
        aff = drylab_docking.evaluate_affinity_heuristic(_coords(atoms), rec)
        cand = {
            "sequence": [str(_atoms_of(peptide_atoms, rid)[0].get("res_name", "UNK")) for rid in window],
            "res_start": window[0][1],
            "res_end": window[-1][1],
            "core_atoms": atoms,
            "num_contacts": aff["num_contacts"],
            "num_clashes": aff["num_clashes"],
            "delta_g": aff["delta_g"],
            "core_len": k,
        }
        if best is None or (cand["num_contacts"], -cand["num_clashes"], cand["delta_g"]) > \
                (best["num_contacts"], -best["num_clashes"], best["delta_g"]):
            best = cand
    assert best is not None
    return best


def calculate_mw(
    residue_names: Sequence[str],
    n_cap: str = "Ac",
    c_cap: str = "NH2",
) -> float:
    """캡핑 보정 포함 분자량(Da)을 계산한다."""
    total = WATER_MASS + sum(
        RESIDUE_MASSES.get(str(r).strip().upper(), DEFAULT_RESIDUE_MASS)
        for r in residue_names
    )
    if (n_cap or "").strip().lower() in ("ac", "acetyl"):
        total += AC_CAP_DELTA
    if (c_cap or "").strip().upper() in ("NH2", "AMIDE"):
        total += AMIDE_CAP_DELTA
    return round(total, 3)


def apply_terminal_caps(
    core: Dict[str, Any],
    n_cap: str = "Ac",
    c_cap: str = "NH2",
) -> Dict[str, Any]:
    """활성코어에 말단 캡핑 주석·질량·전하 보정을 적용한다."""
    seq = list(core.get("sequence", []))
    if not seq:
        raise ValueError("core has empty sequence")
    mw = calculate_mw(seq, n_cap, c_cap)
    return {
        "sequence": seq,
        "n_cap": n_cap,
        "c_cap": c_cap,
        "molecular_weight_da": mw,
        "within_mw_limit": mw <= MW_LIMIT_DA,
        "terminal_charges_neutralized": True,
        "note": "N-terminal acetylation and C-terminal amidation remove terminal charges",
    }


def _find_atom(atoms: List[Dict[str, Any]], names: Sequence[str]) -> Optional[List[float]]:
    wanted = {n.strip().upper() for n in names}
    for a in atoms:
        if str(a.get("atom_name", "")).strip().upper() in wanted:
            return [float(a["x"]), float(a["y"]), float(a["z"])]
    return None


def design_cyclization(
    core_atoms: List[Dict[str, Any]],
    mode: str = "auto",
) -> Dict[str, Any]:
    """고리화 타당성을 평가한다 (좌표 무변형·토폴로지 제안).

    - head-to-tail: N말단 N ~ C말단 C 거리 <= 7.0A 이면 직접 가능
    - disulfide: 2개 CYS 잔기의 CB-CB 거리가 3.0~7.5A 이면 가능
    - 불가 시 최단 CA-CA 잔기쌍을 조작 이황화 위치로 제안한다.
    """
    if not core_atoms:
        raise ValueError("core_atoms must be non-empty")
    rids = _residue_ids(core_atoms)
    first_atoms = _atoms_of(core_atoms, rids[0])
    last_atoms = _atoms_of(core_atoms, rids[-1])

    n_term = _find_atom(first_atoms, ("N",))
    c_term = _find_atom(last_atoms, ("C",))
    nc_dist = _dist(n_term, c_term) if (n_term and c_term) else None

    cys_cbs: List[Tuple[Tuple[str, str], List[float]]] = []
    for rid in rids:
        atoms = _atoms_of(core_atoms, rid)
        res = str(atoms[0].get("res_name", "")).strip().upper() if atoms else ""
        if res == "CYS":
            cb = _find_atom(atoms, ("CB",))
            if cb:
                cys_cbs.append((rid, cb))

    disulfide_pair = None
    for i in range(len(cys_cbs)):
        for j in range(i + 1, len(cys_cbs)):
            d = _dist(cys_cbs[i][1], cys_cbs[j][1])
            if DISULFIDE_CB_MIN <= d <= DISULFIDE_CB_MAX:
                disulfide_pair = {
                    "res_a": cys_cbs[i][0][1], "res_b": cys_cbs[j][0][1], "cb_distance": round(d, 3)
                }
                break
        if disulfide_pair:
            break

    want = (mode or "auto").lower()
    feasible_mode: Optional[str] = None
    if want in ("auto", "head-to-tail", "htt"):
        if nc_dist is not None and nc_dist <= HTT_NC_MAX:
            feasible_mode = "head-to-tail"
    if feasible_mode is None and want in ("auto", "disulfide", "ss"):
        if disulfide_pair is not None:
            feasible_mode = "disulfide"

    engineered = None
    if feasible_mode is None:
        # 최단 CA-CA 쌍을 조작 이황화 후보로 제안하되, 인접 잔기쌍은
        # 기하학적 변형이 크므로 제외하고 이상거리 5.5A에 가장 가까운 쌍 선택
        ca_list = []
        for idx, rid in enumerate(rids):
            ca = _find_atom(_atoms_of(core_atoms, rid), ("CA",))
            if ca:
                ca_list.append((idx, rid, ca))
        best_pair, best_dev = None, None
        for i in range(len(ca_list)):
            for j in range(i + 1, len(ca_list)):
                if abs(ca_list[j][0] - ca_list[i][0]) < 2:
                    continue
                d = _dist(ca_list[i][2], ca_list[j][2])
                dev = abs(d - 5.5)
                if best_dev is None or dev < best_dev:
                    best_dev, best_pair = dev, (ca_list[i][1], ca_list[j][1], d)
        if best_pair is not None:
            engineered = {
                "res_a": best_pair[0][1], "res_b": best_pair[1][1],
                "ca_distance": round(best_pair[2], 3),
                "proposal": "mutate both positions to CYS for engineered disulfide",
            }

    return {
        "feasible": feasible_mode is not None,
        "mode": feasible_mode,
        "n_c_distance": round(nc_dist, 3) if nc_dist is not None else None,
        "disulfide_pair": disulfide_pair,
        "engineered_proposal": engineered,
        "coordinates_modified": False,
    }


def mpo_score(
    *,
    delta_g: float,
    num_contacts: int,
    num_clashes: int,
    molecular_weight_da: float,
    core_len: int = 9,
) -> float:
    """다중매개변수 최적화 점수 (0~1, 높을수록 우수).

    친화도 40% + 접촉밀도 25% + 무충돌 20% + 저분자량 10% + 코어간결 5%.
    코어간결: 상용 3~6-mer 만점, 7~9-mer 예외조항 0.8, 초과분 감점.
    """
    aff_term = max(0.0, min(1.0, -float(delta_g) / 10.0))
    contact_term = max(0.0, min(1.0, float(num_contacts) / 20.0))
    clash_term = 1.0 if int(num_clashes) == 0 else max(0.0, 1.0 - 0.2 * int(num_clashes))
    mw_term = 1.0 if float(molecular_weight_da) <= MW_LIMIT_DA else max(
        0.0, 1.0 - (float(molecular_weight_da) - MW_LIMIT_DA) / MW_LIMIT_DA
    )
    n_len = int(core_len)
    if COMMERCIAL_CORE_MIN <= n_len <= COMMERCIAL_CORE_MAX:
        len_term = 1.0
    elif n_len <= EXCEPTION_CORE_MAX:
        len_term = 0.8
    else:
        len_term = max(0.0, 0.8 - (n_len - EXCEPTION_CORE_MAX) * 0.2)
    score = 0.40 * aff_term + 0.25 * contact_term + 0.20 * clash_term + 0.10 * mw_term + 0.05 * len_term
    return round(max(0.0, min(1.0, score)), 4)


def redesign_peptide_target(
    *,
    target_name: str,
    peptide_atoms: List[Dict[str, Any]],
    receptor_coords: Sequence[Sequence[float]],
    core_len: int = COMMERCIAL_CORE_MAX,
    n_cap: str = "Ac",
    c_cap: str = "NH2",
    cyclization: str = "auto",
) -> Dict[str, Any]:
    """나노펩타이드 재설계 일괄 실행 (코어→캡핑→고리화→MPO).

    반환: {"ok": True, "target": str, "design": {...}}
    실패: {"ok": False, "error": str}
    """
    name = (target_name or "").strip()
    if not name:
        return {"ok": False, "error": "target_name must be a non-empty string"}
    try:
        core = extract_active_core(list(peptide_atoms), receptor_coords, core_len)
        caps = apply_terminal_caps(core, n_cap, c_cap)
        cyc = design_cyclization(core["core_atoms"], cyclization)
        score = mpo_score(
            delta_g=core["delta_g"],
            num_contacts=core["num_contacts"],
            num_clashes=core["num_clashes"],
            molecular_weight_da=caps["molecular_weight_da"],
            core_len=core["core_len"],
        )
    except (ValueError, KeyError, TypeError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    design = {
        "target": name,
        "core_sequence_3letter": core["sequence"],
        "core_residues": f"{core['res_start']}-{core['res_end']}",
        "core_len": core["core_len"],
        "core_delta_g": core["delta_g"],
        "core_contacts": core["num_contacts"],
        "core_clashes": core["num_clashes"],
        "caps": caps,
        "cyclization": cyc,
        "mpo_score": score,
        "structure_preserved": True,
    }
    return {"ok": True, "target": name, "design": design}
