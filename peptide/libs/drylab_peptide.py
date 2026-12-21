"""펩타이드 리간드 파싱 및 수용체 결합 스크리닝 (표준 라이브러리 전용).

PDB 내 펩타이드 리간드 원자를 추출하고, 수용체와의 결합 친화도를
접촉/충돌 휴리스틱으로 평가·순위화한다.
TASK_PLAN-20260917-drylab-paper-and-peptide.md 공개 계약 준수.

물(All HOH/WAT) 및 단원자 이온은 펩타이드 후보에서 제외된다.
친화도 계산은 drylab_docking 휴리스틱을 재사용하며, 펩타이드 길이에
정규화된 per-residue 점수를 함께 제공한다 (길이 편향 완화).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import drylab_biophysics
import drylab_docking

__all__ = [
    "parse_peptide_atoms",
    "calculate_peptide_affinity",
    "screen_peptide_target",
]

WATER_RESIDUES = {"HOH", "WAT", "H2O", "OHH"}
ION_RESIDUES = {
    "NA", "CL", "K", "CA", "MG", "MN", "ZN", "CU", "FE", "CO", "NI",
    "CD", "HG", "PB", "IOD", "BR", "F", "SO4", "PO4",
}


def _is_solvent(res_name: str) -> bool:
    name = (res_name or "").strip().upper()
    return name in WATER_RESIDUES or name in ION_RESIDUES


def parse_peptide_atoms(
    pdb_text: str | bytes,
    chain_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """PDB 텍스트에서 펩타이드 리간드 원자 목록을 추출한다.

    chain_id 지정 시 해당 체인의 비단백질(HETATM) 원자를 반환하고,
    미지정 시 물/이온을 제외한 HETATM 체인을 자동 탐색한다.
    각 원자는 drylab_biophysics.parse_pdb_atoms 스키마를 따른다.
    """
    atoms = drylab_biophysics.parse_pdb_atoms(pdb_text)
    hetero = [a for a in atoms if a.get("record_type") == "HETATM"]
    candidates = [a for a in hetero if not _is_solvent(a.get("res_name", ""))]
    if chain_id is not None:
        wanted = str(chain_id).strip().upper()
        return [a for a in candidates if str(a.get("chain_id", "")).strip().upper() == wanted]
    return candidates


def _coords_of(atoms: List[Dict[str, Any]]) -> List[List[float]]:
    return [[float(a["x"]), float(a["y"]), float(a["z"])] for a in atoms]


def calculate_peptide_affinity(
    peptide_atoms: List[Dict[str, Any]],
    receptor_coords: Sequence[Sequence[float]],
) -> Dict[str, Any]:
    """펩타이드-수용체 결합 친화도를 평가한다.

    반환: {"delta_g": float, "delta_g_per_residue": float,
           "num_contacts": int, "num_clashes": int,
           "num_peptide_atoms": int, "num_residues": int}
    """
    if not peptide_atoms:
        raise ValueError("peptide_atoms must be non-empty")
    residues = sorted({(str(a.get("chain_id", "")), str(a.get("res_seq", ""))) for a in peptide_atoms})
    base = drylab_docking.evaluate_affinity_heuristic(
        _coords_of(peptide_atoms), receptor_coords
    )
    n_res = len(residues) or 1
    return {
        "delta_g": base["delta_g"],
        "delta_g_per_residue": round(base["delta_g"] / n_res, 3),
        "num_contacts": base["num_contacts"],
        "num_clashes": base["num_clashes"],
        "num_peptide_atoms": base["num_ligand_atoms"],
        "num_residues": len(residues),
    }


def screen_peptide_target(
    *,
    target_name: str,
    receptor_coords: Sequence[Sequence[float]],
    peptide_libs: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """다중 펩타이드 후보를 단일 수용체에 대해 순위화한다.

    반환: {"ok": True, "target": str, "results": [...], "best": {...}}
    실패: {"ok": False, "error": str}
    results 항목: {"peptide": str, "rank": int, "delta_g": float, ...}
    """
    name = (target_name or "").strip()
    if not name:
        return {"ok": False, "error": "target_name must be a non-empty string"}
    if not peptide_libs:
        return {"ok": False, "error": "peptide_libs must be non-empty"}
    try:
        rec = list(receptor_coords)
        if not rec:
            raise ValueError("receptor_coords must be non-empty")
    except (TypeError, ValueError) as exc:
        return {"ok": False, "error": f"Invalid receptor_coords: {exc}"}

    scored: List[Dict[str, Any]] = []
    for pep_name, pep_atoms in peptide_libs.items():
        try:
            aff = calculate_peptide_affinity(list(pep_atoms), rec)
        except (ValueError, KeyError, TypeError) as exc:
            return {"ok": False, "error": f"peptide {pep_name!r}: {exc}"}
        scored.append({"peptide": str(pep_name), **aff})

    scored.sort(key=lambda r: (r["delta_g"], r["peptide"]))
    for i, entry in enumerate(scored):
        entry["rank"] = i + 1
    return {
        "ok": True,
        "target": name,
        "results": scored,
        "best": dict(scored[0]),
        "num_candidates": len(scored),
    }
