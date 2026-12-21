"""생물리학 시뮬레이션 및 분자 구조 분석 모듈 (표준 라이브러리 + NumPy/SciPy 전용).

인실리코 AI-DryLab 계산 생물리학(Biophysics) 핵심 엔진.
TASK_PLAN-20260916-drylab-biophysics-sim.md 공개 계약 준수.

3D 고분자 좌표 파싱, 거리 행렬 계산, 회전 반경(Rg), SVD/Kabsch 최적 중첩 기반 RMSD,
Lennard-Jones 6-12 및 쿨롱 정전기 상호작용 에너지 평가.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np

__all__ = [
    "parse_pdb_atoms",
    "calculate_distance_matrix",
    "calculate_rmsd",
    "calculate_radius_of_gyration",
    "calculate_interaction_energy",
    "calculate_buried_surface_area",
    "calculate_desolvation_penalty",
    "evaluate_receptor_binding",
]

COULOMB_CONSTANT = 332.0636  # kcal * Angstrom / (mol * e^2)


def default_root() -> Path:
    """DRYLAB_ROOT 환경변수 우선, 미설정 시 저장소 루트 추론."""
    root = os.environ.get("DRYLAB_ROOT", "")
    if root:
        return Path(root)
    # this file: <root>/shared-services/libs/drylab_biophysics.py
    return Path(__file__).resolve().parents[2]


def parse_pdb_atoms(
    pdb_text: Union[str, bytes],
    *,
    atom_types: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """PDB 텍스트에서 ATOM 및 HETATM 레코드를 파싱하여 원자 구조 목록을 반환한다 (R1).

    반환 항목 필수 키:
      - 'atom_name': str (예: 'CA', 'N')
      - 'res_name': str (예: 'ALA', 'GLY')
      - 'chain_id': str (예: 'A')
      - 'res_seq': int (레지듀 번호)
      - 'x': float (X 좌표, Å)
      - 'y': float (Y 좌표, Å)
      - 'z': float (Z 좌표, Å)
      - 'record_type': str ('ATOM' 또는 'HETATM')
      - 'element': str (원소 기호)
    """
    if isinstance(pdb_text, (bytes, bytearray)):
        raw_str = pdb_text.decode("utf-8", errors="replace")
    elif isinstance(pdb_text, str):
        raw_str = pdb_text
    else:
        return []

    lines = raw_str.splitlines()
    atoms: List[Dict[str, Any]] = []
    filter_types = set(atom_types) if atom_types else None

    for line in lines:
        if not (line.startswith("ATOM") or line.startswith("HETATM")):
            continue

        # 표준 PDB 컬럼 규격 준수 파싱
        rec_type = line[0:6].strip()
        atom_name = line[12:16].strip()
        res_name = line[17:20].strip()
        chain_id = line[21:22].strip() if len(line) > 21 else ""

        res_seq_str = line[22:26].strip() if len(line) >= 26 else ""
        try:
            res_seq = int(res_seq_str)
        except ValueError:
            res_seq = res_seq_str

        # 좌표 파싱 (31-38, 39-46, 47-54)
        if len(line) < 54:
            continue
        try:
            x = float(line[30:38].strip())
            y = float(line[38:46].strip())
            z = float(line[46:54].strip())
        except ValueError:
            continue

        # 원소 기호 (77-78) 또는 atom_name 기반 추론
        element = ""
        if len(line) >= 78:
            element = line[76:78].strip()
        if not element:
            # atom_name에서 첫 글자 또는 영문자 추출
            alpha = "".join([c for c in atom_name if c.isalpha()])
            element = alpha[0] if alpha else ""

        if filter_types and atom_name not in filter_types:
            continue

        atom_data: Dict[str, Any] = {
            "record_type": rec_type,
            "atom_name": atom_name,
            "res_name": res_name,
            "chain_id": chain_id,
            "res_seq": res_seq,
            "x": x,
            "y": y,
            "z": z,
            "element": element,
        }
        atoms.append(atom_data)

    return atoms


def calculate_distance_matrix(
    coords_a: Union[np.ndarray, List[Any]],
    coords_b: Optional[Union[np.ndarray, List[Any]]] = None,
) -> np.ndarray:
    """원자 좌표 세트 간의 유클리드 거리 행렬(Pairwise Distance Matrix)을 계산한다.

    coords_a: shape (N, 3)
    coords_b: shape (M, 3) (None인 경우 A와 A 자기 자신의 거리 계산, shape (N, N))
    반환: shape (N, M) 또는 (N, N)의 float ndarray
    """
    a = np.asarray(coords_a, dtype=float)
    if a.size == 0:
        return np.empty((0, 0), dtype=float)

    if a.ndim == 1 and a.shape[0] == 3:
        a = a.reshape(1, 3)

    if coords_b is None:
        b = a
    else:
        b = np.asarray(coords_b, dtype=float)
        if b.size == 0:
            return np.empty((a.shape[0], 0), dtype=float)
        if b.ndim == 1 and b.shape[0] == 3:
            b = b.reshape(1, 3)

    # 브로드캐스팅 기반 거리 계산
    diff = a[:, np.newaxis, :] - b[np.newaxis, :, :]
    return np.linalg.norm(diff, axis=-1)


def calculate_rmsd(
    coords_a: Union[np.ndarray, List[Any]],
    coords_b: Union[np.ndarray, List[Any]],
    *,
    superimpose: bool = True,
) -> float:
    """두 구조 간의 최소 자승 평균 제곱근 편차(RMSD)를 계산한다 (R2).

    superimpose=True인 경우 SVD/Kabsch 알고리즘을 사용하여 병진 및 회전을
    최적 중첩한 후의 최소 RMSD를 계산한다.
    동일 구조의 강체 회전/이동체에 대해 RMSD=0.0(허용 오차 1e-4 이내)에 수렴한다.
    """
    p = np.asarray(coords_a, dtype=float)
    q = np.asarray(coords_b, dtype=float)

    if p.shape != q.shape:
        raise ValueError(f"Shape mismatch in RMSD calculation: {p.shape} vs {q.shape}")

    n = p.shape[0]
    if n == 0:
        return 0.0
    if p.ndim == 1:
        p = p.reshape(1, 3)
        q = q.reshape(1, 3)
        n = 1

    if not superimpose:
        diff = p - q
        return float(np.sqrt(np.mean(np.sum(diff**2, axis=-1))))

    # SVD/Kabsch 최적 중첩 알고리즘
    # 1. 중심점(Centroid) 계산 및 원점 이동
    p_centroid = np.mean(p, axis=0)
    q_centroid = np.mean(q, axis=0)

    p_centered = p - p_centroid
    q_centered = q - q_centroid

    # 1개 원자인 경우 중심점 중첩 후 거리 0
    if n == 1:
        return 0.0

    # 2. 공분산 행렬 H = P^T Q, SVD(H) = U S V^T
    h = p_centered.T @ q_centered
    u, singular_values, vt = np.linalg.svd(h)

    # 3. 반사(improper rotation, det = -1) 방지: 최소 특이값 부호를 뒤집어
    #    R ∈ SO(3)을 강제한다. 거울상(enantiomer)은 RMSD=0으로 겹치지 않는다.
    #    det(U V^T) = det(U) det(V^T) = det(U) det(Vt)
    if (np.linalg.det(u) * np.linalg.det(vt)) < 0.0:
        singular_values = singular_values.copy()
        singular_values[-1] *= -1.0

    # 4. 좌표를 직접 회전하지 않고 부호 보정된 특이값으로 RMSD를 계산
    #    (구성한 R을 다시 곱하는 경로보다 수치적으로 안정)
    p_ssq = float(np.sum(p_centered * p_centered))
    q_ssq = float(np.sum(q_centered * q_centered))
    msd = (p_ssq + q_ssq - 2.0 * float(np.sum(singular_values))) / float(n)
    if msd < 0.0:
        msd = 0.0
    return float(np.sqrt(msd))


def calculate_radius_of_gyration(
    coords: Union[np.ndarray, List[Any]],
    masses: Optional[Union[np.ndarray, List[float]]] = None,
) -> float:
    """원자 좌표 세트의 회전 반경(Radius of Gyration, Rg)을 계산한다 (R1).

    Rg = sqrt( sum(m_i * ||r_i - r_cm||^2) / sum(m_i) )
    masses가 None인 경우 모든 원자의 질량을 균일하게 1.0으로 취급한다.
    반환: 양의 부동소수점 물리량 (단위: Å)
    """
    r = np.asarray(coords, dtype=float)
    if r.size == 0:
        return 0.0

    if r.ndim == 1 and r.shape[0] == 3:
        r = r.reshape(1, 3)

    n = r.shape[0]
    if n <= 1:
        return 0.0

    if masses is not None:
        m = np.asarray(masses, dtype=float)
        if m.shape[0] != n:
            raise ValueError(f"Masses count ({m.shape[0]}) does not match atoms count ({n})")
        total_mass = np.sum(m)
        if total_mass <= 0:
            raise ValueError("Total mass must be strictly positive")
        center_of_mass = np.sum(r * m[:, np.newaxis], axis=0) / total_mass
        sq_dist = np.sum((r - center_of_mass) ** 2, axis=-1)
        rg = np.sqrt(np.sum(m * sq_dist) / total_mass)
    else:
        centroid = np.mean(r, axis=0)
        sq_dist = np.sum((r - centroid) ** 2, axis=-1)
        rg = np.sqrt(np.mean(sq_dist))

    return float(rg)


def calculate_interaction_energy(
    coords_a: Union[np.ndarray, List[Any]],
    coords_b: Union[np.ndarray, List[Any]],
    *,
    charges_a: Optional[Union[np.ndarray, List[float]]] = None,
    charges_b: Optional[Union[np.ndarray, List[float]]] = None,
    sigma: float = 3.5,
    epsilon: float = 0.15,
    dielectric: float = 1.0,
    cutoff: Optional[float] = None,
) -> Dict[str, float]:
    """두 분자 좌표 세트 간의 비공유 결합 상호작용 에너지를 계산한다 (R3).

    1. Lennard-Jones 6-12 포텐셜 (V_LJ = 4*epsilon * [(sigma/r)^12 - (sigma/r)^6])
    2. Coulomb 정전기 포텐셜 (V_coulomb = (k_e * q_a * q_b) / (dielectric * r))
    극단적 steric clash (r -> 0) 발생 시 양의 가파른 반발 에너지를 산출한다.

    반환:
      {
        "total_energy": float (kcal/mol),
        "lj_energy": float (kcal/mol),
        "coulomb_energy": float (kcal/mol),
        "steric_clash_count": int,
        "min_distance": float (Å),
      }
    """
    a = np.asarray(coords_a, dtype=float)
    b = np.asarray(coords_b, dtype=float)

    if a.size == 0 or b.size == 0:
        return {
            "total_energy": 0.0,
            "lj_energy": 0.0,
            "coulomb_energy": 0.0,
            "steric_clash_count": 0,
            "min_distance": 0.0,
        }

    if a.ndim == 1:
        a = a.reshape(1, 3)
    if b.ndim == 1:
        b = b.reshape(1, 3)

    # Pairwise 거리 계산
    diff = a[:, np.newaxis, :] - b[np.newaxis, :, :]
    distances = np.linalg.norm(diff, axis=-1)

    with np.errstate(all="ignore"):
        min_dist = float(np.nanmin(distances)) if distances.size > 0 else 0.0
    clash_count = int(np.sum(np.isfinite(distances) & (distances < 2.0)))

    # 0-거리·오버플로 가드: (sigma/r)^12 가 float64 상한을 넘지 않도록
    # r_floor = max(|sigma| * 1e-6, 1e-12). 고정 0.05Å 클립은 r < 0.05에서
    # 반발 에너지가 평탄화되어 극한 steric clash를 구분하지 못했다.
    sigma_abs = abs(float(sigma))
    r_floor = max(sigma_abs * 1e-6, 1e-12)
    r_safe = np.maximum(np.where(np.isfinite(distances), distances, np.inf), r_floor)

    # 1. Lennard-Jones 6-12 (제곱 누적으로 pow 오버플로 완화)
    ratio2 = (sigma_abs / r_safe) ** 2
    ratio6 = ratio2 * ratio2 * ratio2
    lj_matrix = 4.0 * float(epsilon) * (ratio6 * ratio6 - ratio6)
    lj_matrix = np.where(np.isfinite(lj_matrix), lj_matrix, 0.0)

    # 2. Coulomb 정전기 에너지 계산
    coulomb_matrix = np.zeros_like(distances)
    if charges_a is not None and charges_b is not None:
        qa = np.asarray(charges_a, dtype=float)
        qb = np.asarray(charges_b, dtype=float)
        if qa.ndim == 1:
            qa = qa.reshape(-1, 1)
        if qb.ndim == 1:
            qb = qb.reshape(1, -1)
        q_prod = qa * qb
        dielectric_safe = float(dielectric)
        if (not np.isfinite(dielectric_safe)) or abs(dielectric_safe) < 1e-12:
            dielectric_safe = 1.0
        denom = dielectric_safe * r_safe
        with np.errstate(divide="ignore", invalid="ignore"):
            coulomb_matrix = (COULOMB_CONSTANT * q_prod) / denom
        coulomb_matrix = np.where(np.isfinite(coulomb_matrix), coulomb_matrix, 0.0)

    # Cutoff 적용 (필요 시)
    if cutoff is not None and cutoff > 0:
        mask = distances <= cutoff
        lj_matrix = np.where(mask, lj_matrix, 0.0)
        coulomb_matrix = np.where(mask, coulomb_matrix, 0.0)

    lj_energy = float(np.sum(lj_matrix))
    coulomb_energy = float(np.sum(coulomb_matrix))
    total_energy = lj_energy + coulomb_energy

    def _qround(value: float, digits: int) -> float:
        if not np.isfinite(value):
            return value
        return round(value, digits)

    return {
        "total_energy": _qround(total_energy, 6),
        "lj_energy": _qround(lj_energy, 6),
        "coulomb_energy": _qround(coulomb_energy, 6),
        "steric_clash_count": clash_count,
        "min_distance": _qround(min_dist, 4),
    }


# ------------------------------------------------------------------------------
# R4: 3D 나노펩타이드-수용체 결합 트윈 정밀화 (Task 12 Stage 2b)
# ------------------------------------------------------------------------------

# 원자별 van der Waals 반경 (Å) — 매몰 표면적 계산용 (Bondi 1964)
VDW_RADII: Dict[str, float] = {
    "H": 1.20, "C": 1.70, "N": 1.55, "O": 1.52, "S": 1.80,
    "P": 1.80, "MG": 1.73, "ZN": 1.39, "FE": 1.94, "CA": 1.76,
}

# 원자별 탈용매화 파라미터 (kcal/mol/Å²) — 소수성/친수성 표면 구분
# Eisenberg-McLachlan(1986) 계수의 경량 근사: 소수성 표면은 양의 탈용매화 페널티,
# 친수성(극성) 표면은 음의 재용매화 안정화.
DESOLVATION_PARAMS: Dict[str, float] = {
    "H": 0.012, "C": 0.016, "N": -0.008, "O": -0.008, "S": 0.018,
    "P": 0.016, "MG": -0.005, "ZN": -0.005, "FE": -0.005, "CA": 0.012,
}

HYDROPHOBIC_ELEMENTS = {"C", "S", "P"}


def _count_polar_contacts(
    ligand_coords: Union[np.ndarray, List[Any]],
    receptor_coords: Union[np.ndarray, List[Any]],
    *,
    contact_cutoff: float = 3.5,
) -> int:
    """N/O-N/O 원자 간 접촉 쌍 수(수소결합망 근사, Task 12 Stage 2b)."""
    def _polar_xyz(coords: Any) -> np.ndarray:
        pts = []
        for a in coords:
            if isinstance(a, dict):
                if (a.get("element") or "").upper() in ("N", "O"):
                    pts.append([float(a["x"]), float(a["y"]), float(a["z"])])
            # bare xyz input: element unknown -> skip (conservative)
        return np.asarray(pts, dtype=float) if pts else np.empty((0, 3), dtype=float)

    lig = _polar_xyz(ligand_coords)
    rec = _polar_xyz(receptor_coords)
    if lig.size == 0 or rec.size == 0:
        return 0
    dmat = calculate_distance_matrix(lig, rec)
    return int(np.sum(dmat <= float(contact_cutoff)))


def _element_radius(element: str) -> float:
    return VDW_RADII.get((element or "C").upper(), 1.70)


def calculate_buried_surface_area(
    ligand_coords: Union[np.ndarray, List[Any]],
    receptor_coords: Union[np.ndarray, List[Any]],
    *,
    probe_radius: float = 1.4,
    exposure_cutoff_fraction: float = 0.15,
) -> Dict[str, Any]:
    """리간드-수용체 복합체 형성 시 매몰 표면적(Buried SAS, Å²)을 계산한다 (R4).

    Shrake-Rupley 근사의 경량 이항 구현: 각 리간드 원자에 접점 구면 샘플링
    (약 92 point)을 두고, 수용체 원자 vdw 구와 겹치는 샘플 비율로 노출도를
    추정한다. 복합체 형성 전(리간드 단독)과 후(수용체 존재) 노출 면적 차이가
    매몰 표면적이다.

    반환:
      {
        "buried_sas": float (Å²),
        "total_sas": float (Å²) — 리간드 단독 노출 면적,
        "buried_fraction": float (0~1),
        "hydrophobic_buried_sas": float (Å²),
        "polar_buried_sas": float (Å²),
        "num_ligand_atoms": int,
        "num_receptor_atoms": int,
      }
    """
    lig = np.asarray(
        [[float(a["x"]), float(a["y"]), float(a["z"])] for a in ligand_coords],
        dtype=float,
    ) if ligand_coords and isinstance(ligand_coords[0], dict) else np.asarray(ligand_coords, dtype=float)
    rec = np.asarray(
        [[float(a["x"]), float(a["y"]), float(a["z"])] for a in receptor_coords],
        dtype=float,
    ) if receptor_coords and isinstance(receptor_coords[0], dict) else np.asarray(receptor_coords, dtype=float)

    if lig.size == 0:
        raise ValueError("ligand_coords must be a non-empty coordinate set")
    if lig.ndim == 1:
        lig = lig.reshape(1, 3)

    elements = []
    for a in ligand_coords:
        if isinstance(a, dict):
            elements.append((a.get("element") or "C").upper())
        else:
            elements.append("C")

    # 접점 구면 샘플링: 피보나치 스파이럴 92 point (Shrake-Rupley 규격)
    n_samples = 92
    indices = np.arange(0, n_samples, dtype=float) + 0.5
    phi = np.arccos(1.0 - 2.0 * indices / n_samples)
    theta = np.pi * (1.0 + 5.0 ** 0.5) * indices
    sphere = np.stack([
        np.cos(theta) * np.sin(phi),
        np.sin(theta) * np.sin(phi),
        np.cos(phi),
    ], axis=-1)

    # 수용체 원소 목록 (dict 원자 기록에서 추출, bare xyz면 C로 근사)
    rec_elements: List[str] = []
    for a in receptor_coords:
        if isinstance(a, dict):
            rec_elements.append((a.get("element") or "C").upper())
        else:
            rec_elements.append("C")

    def _solvent_exposed(coords: np.ndarray, exclude: Optional[np.ndarray],
                         exclude_elements: Optional[List[str]] = None,
                         self_index_offset: int = -1) -> float:
        total = 0.0
        for i, (xyz, elem) in enumerate(zip(coords, elements)):
            r = _element_radius(elem) + float(probe_radius)
            points = xyz[None, :] + r * sphere
            exposed = n_samples
            if exclude is not None and exclude.size > 0:
                # 다른 원자의 vdw 구와 겹치는 샘플만 제거 (자기 자신은 exclude에 없음)
                for j, other in enumerate(exclude):
                    ro = _element_radius(
                        (exclude_elements[j] if exclude_elements and j < len(exclude_elements) else "C")
                    ) + float(probe_radius)
                    dist = np.linalg.norm(points - other[None, :], axis=-1)
                    exposed -= int(np.sum(dist < ro))
            total += 4.0 * np.pi * r * r * max(exposed, 0) / n_samples
        return total

    total_sas = _solvent_exposed(lig, None)
    complex_sas = _solvent_exposed(lig, rec, rec_elements)
    buried = max(0.0, total_sas - complex_sas)

    # 소수성/극성 매몰 분해: 원자별 [단독 노출 - 수용체 존재 시 노출] 정확 분해.
    # 자기 원자 샘플 제거는 수용체 루프와 무관 — 단독 노출 계산에서 ligand 자기 군집만 처리.
    hydro_buried = 0.0
    polar_buried = 0.0
    if buried > 0.0 and rec.size > 0:
        for i, (xyz, elem) in enumerate(zip(lig, elements)):
            r = _element_radius(elem) + float(probe_radius)
            points = xyz[None, :] + r * sphere

            # (a) 단독 노출: ligand 자기 군집(자기 자신 제외)만 블록
            exposed_alone = n_samples
            for j, other in enumerate(lig):
                if j == i:
                    continue
                ro = _element_radius(elements[j]) + float(probe_radius)
                exposed_alone -= int(np.sum(np.linalg.norm(points - other[None, :], axis=-1) < ro))

            # (b) 복합체 노출: 수용체 vdw 구가 추가로 블록
            exposed_complex = exposed_alone
            for j, other in enumerate(rec):
                ro = _element_radius(rec_elements[j]) + float(probe_radius)
                exposed_complex -= int(np.sum(np.linalg.norm(points - other[None, :], axis=-1) < ro))

            # ec <= ea는 물리적으로 보장(수용체는 샘플을 추가로만 블록), diff >= 0.
            # diff는 원자 1개가 매몰할 수 있는 상한(전체 샘플 수)으로 클램프 — 완전 폐색
            # 원자(ea<0)의 매몰 기여를 보존하면서 구면 면적 초과를 방지한다.
            diff_samples = max(0, min(exposed_alone - exposed_complex, n_samples))
            atom_buried = 4.0 * np.pi * r * r * diff_samples / n_samples
            if elem in HYDROPHOBIC_ELEMENTS:
                hydro_buried += atom_buried
            else:
                polar_buried += atom_buried

    fraction = buried / total_sas if total_sas > 0 else 0.0
    return {
        "buried_sas": round(buried, 2),
        "total_sas": round(total_sas, 2),
        "buried_fraction": round(min(1.0, fraction), 4),
        "hydrophobic_buried_sas": round(hydro_buried, 2),
        "polar_buried_sas": round(polar_buried, 2),
        "num_ligand_atoms": int(lig.shape[0]),
        "num_receptor_atoms": int(rec.shape[0]) if rec.size else 0,
    }


def calculate_desolvation_penalty(
    buried_sas: float,
    hydrophobic_buried_sas: float,
    polar_buried_sas: float,
) -> float:
    """매몰 표면적 기반 탈용매화 자유에너지 페널티(ΔG_desolv, kcal/mol)를 계산한다 (R4).

    Eisenberg-McLachlan 계수의 경량 근사:
    - 소수성 매몰 표면은 양의 탈용매화 페널티(에너지 상승),
    - 극성 매몰 표면은 수소결합망 붕괴 페널티로 추가 가중.
    ΔG_desolv > 0이면 결합이 탈용매화 비용보다 유리하지 않음(Affinity Mirage 신호).
    """
    sas = float(buried_sas)
    hydro = float(hydrophobic_buried_sas)
    polar = float(polar_buried_sas)
    if not all(np.isfinite([sas, hydro, polar])) or sas <= 0.0:
        return 0.0
    # 소수성: +0.016 kcal/mol/Å², 극성: 수소결합 붕괴 가중 +0.024 kcal/mol/Å²
    penalty = hydro * 0.016 + polar * 0.024
    return round(penalty, 4)


def evaluate_receptor_binding(
    ligand_coords: Union[np.ndarray, List[Any]],
    receptor_coords: Union[np.ndarray, List[Any]],
    *,
    charges_ligand: Optional[Union[np.ndarray, List[float]]] = None,
    charges_receptor: Optional[Union[np.ndarray, List[float]]] = None,
    desolvation_limit: float = 6.5,
) -> Dict[str, Any]:
    """3D 나노펩타이드-수용체 포켓 결합 트윈 종합 평가 (R4, Task 12 Stage 2b).

    결합 기하(접촉/충돌), 매몰 표면적, 탈용매화 페널티, 순 결합 자유에너지를
    한 번에 산출한다. OpenCode의 SovereignInSilicoPipeline 계약
    (evaluate_affinity_mirage_filter)과 동일 판정 기준을 공유:
    ΔG_net = ΔG_binding − ΔG_desolv < −6.5 kcal/mol 이면 결합 유효.

    반환:
      {
        "binding_geometry": {...} (drylab_docking.evaluate_affinity_heuristic 스키마),
        "interaction_energy": {...} (calculate_interaction_energy 스키마),
        "buried_surface": {...} (calculate_buried_surface_area 스키마),
        "desolvation_penalty": float (kcal/mol),
        "delta_g_binding": float (kcal/mol),
        "delta_g_net": float (kcal/mol),
        "binding_valid": bool,
      }
    """
    def _xyz_only(coords: Any) -> List[Tuple[float, float, float]]:
        """Dict atom records -> bare xyz tuples for drylab_docking."""
        if coords is not None and len(coords) > 0 and isinstance(coords[0], dict):
            return [(float(a["x"]), float(a["y"]), float(a["z"])) for a in coords]
        return coords

    # 결합 기하: drylab_docking 휴리스틱 재사용 (중복 금지)
    try:
        from drylab_docking import evaluate_affinity_heuristic

        geometry = evaluate_affinity_heuristic(_xyz_only(ligand_coords), _xyz_only(receptor_coords))
    except ImportError:
        # libs 간 상대 import 불가 환경 폴백: 자체 경량 계산
        geometry = None

    energy = calculate_interaction_energy(_xyz_only(ligand_coords), _xyz_only(receptor_coords),
                                          charges_a=charges_ligand, charges_b=charges_receptor)
    surface = calculate_buried_surface_area(ligand_coords, receptor_coords)
    desolv = calculate_desolvation_penalty(
        surface["buried_sas"], surface["hydrophobic_buried_sas"], surface["polar_buried_sas"],
    )

    if geometry is None:
        # 폴백: 접촉/충돌 기반 경량 ΔG
        lig = np.asarray(ligand_coords, dtype=float).reshape(-1, 3)
        rec = np.asarray(receptor_coords, dtype=float).reshape(-1, 3)
        if lig.size and rec.size:
            dmat = calculate_distance_matrix(lig, rec)
            contacts = int(np.sum(dmat < 5.0))
            clashes = int(np.sum(dmat < 2.0))
            geometry = {"delta_g": round(-(contacts * 0.30) + (clashes * 2.50), 3),
                        "num_contacts": contacts, "num_clashes": clashes,
                        "num_ligand_atoms": int(lig.shape[0])}
        else:
            geometry = {"delta_g": 0.0, "num_contacts": 0, "num_clashes": 0, "num_ligand_atoms": 0}

    delta_g_binding = float(geometry["delta_g"])
    # 극성 접촉 항(수소결합망 근사): N/O 원자 간 접촉 쌍당 -0.45 kcal/mol
    # — 극성 매몰 표면이 클수록 수소결합 안정화를 반영해 결합 에너지를 보정한다.
    polar_contacts = _count_polar_contacts(ligand_coords, receptor_coords)
    polar_bonus = -0.45 * polar_contacts
    delta_g_binding = round(delta_g_binding + polar_bonus, 4)
    delta_g_net = round(delta_g_binding - desolv, 4)
    return {
        "binding_geometry": geometry,
        "interaction_energy": energy,
        "buried_surface": surface,
        "desolvation_penalty": desolv,
        "delta_g_binding": round(delta_g_binding, 4),
        "delta_g_net": delta_g_net,
        "binding_valid": bool(delta_g_net < -float(desolvation_limit)),
    }
