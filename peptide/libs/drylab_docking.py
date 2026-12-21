"""분자 도킹 및 결합 친화도 어댑터 (표준 라이브러리 전용).

인실리코 생물리학 계층의 도킹 담당 모듈.
TASK_PLAN-20260916-drylab-biophysics-sim.md 공개 계약 준수.

외부 도킹 바이너리(Vina 등) 미설치 환경에서도 자체 내장 물리
휴리스틱으로 동작하는 플러거블·내결함성 아키텍처를 제공한다.
내장 휴리스틱은 실제 도킹 엔진을 대체하지 않으며, 결과 딕셔너리의
backend 필드("internal" | "vina")로 계산 경로를 항상 명시한다.
"""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple

__all__ = [
    "calculate_binding_pocket",
    "evaluate_affinity_heuristic",
    "parse_docking_output",
    "run_docking_simulation",
]

VINA_ROW_RE = re.compile(
    r"^\s*(\d+)\s+(-?\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s*$"
)


def _as_xyz(coord: Sequence[Any], label: str) -> Tuple[float, float, float]:
    try:
        x, y, z = coord
        return (float(x), float(y), float(z))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid 3D coordinate {label}: {coord!r}") from exc
    except Exception as exc:  # unpack 오류 등
        raise ValueError(f"Invalid 3D coordinate {label}: {coord!r}") from exc


def _validate_coords(coords: Sequence[Sequence[Any]], label: str) -> List[Tuple[float, float, float]]:
    if coords is None or not isinstance(coords, (list, tuple)) or len(coords) == 0:
        raise ValueError(f"{label} must be a non-empty coordinate list")
    return [_as_xyz(c, f"{label}[{i}]") for i, c in enumerate(coords)]


def calculate_binding_pocket(
    coords: Sequence[Sequence[float]],
    padding: float = 5.0,
) -> Dict[str, Any]:
    """수용체 원자 좌표로부터 결합 부위 바운딩 박스를 계산한다.

    반환: {"center": [cx, cy, cz], "size": [sx, sy, sz],
           "min": [...], "max": [...], "num_atoms": int, "padding": float}
    """
    pts = _validate_coords(coords, "coords")
    try:
        pad = float(padding)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid padding: {padding!r}") from exc
    if pad < 0:
        raise ValueError(f"padding must be >= 0 (got {padding!r})")

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    zs = [p[2] for p in pts]
    lo = [min(xs), min(ys), min(zs)]
    hi = [max(xs), max(ys), max(zs)]
    center = [(a + b) / 2.0 for a, b in zip(lo, hi)]
    size = [(b - a) + 2.0 * pad for a, b in zip(lo, hi)]
    return {
        "center": center,
        "size": size,
        "min": lo,
        "max": hi,
        "num_atoms": len(pts),
        "padding": pad,
    }


def evaluate_affinity_heuristic(
    ligand_coords: Sequence[Sequence[float]],
    receptor_coords: Sequence[Sequence[float]],
    *,
    contact_cutoff: float = 5.0,
    clash_cutoff: float = 2.0,
) -> Dict[str, Any]:
    """접촉/충돌 계수 기반 결합 자유에너지 휴리스틱(ΔG, kcal/mol)을 평가한다.

    실제 물리 엔진이 아닌 경량 근사이며, 순위 비교·파이프라인
    스모크 테스트용이다. 반환: {"delta_g": float, "num_contacts": int,
    "num_clashes": int, "num_ligand_atoms": int}
    """
    lig = _validate_coords(ligand_coords, "ligand_coords")
    rec = _validate_coords(receptor_coords, "receptor_coords")
    try:
        contact_d = float(contact_cutoff)
        clash_d = float(clash_cutoff)
    except (TypeError, ValueError) as exc:
        raise ValueError("cutoffs must be numeric") from exc
    if not (0 < clash_d < contact_d):
        raise ValueError("require 0 < clash_cutoff < contact_cutoff")

    contacts = 0
    clashes = 0
    for lx, ly, lz in lig:
        nearest_sq: Optional[float] = None
        for rx, ry, rz in rec:
            d_sq = (lx - rx) ** 2 + (ly - ry) ** 2 + (lz - rz) ** 2
            if nearest_sq is None or d_sq < nearest_sq:
                nearest_sq = d_sq
        nearest = math.sqrt(nearest_sq if nearest_sq is not None else float("inf"))
        if nearest < clash_d:
            clashes += 1
        elif nearest <= contact_d:
            contacts += 1

    delta_g = -(contacts * 0.30) + (clashes * 2.50)
    return {
        "delta_g": round(delta_g, 3),
        "num_contacts": contacts,
        "num_clashes": clashes,
        "num_ligand_atoms": len(lig),
    }


def parse_docking_output(output_text: str | bytes) -> List[Dict[str, Any]]:
    """Vina 계열 도킹 출력 테이블을 파싱하여 포즈 랭킹을 반환한다.

    각 항목: {"rank": int, "affinity": float,
              "rmsd_lb": float, "rmsd_ub": float}
    affinity 기준 오름차순(강한 결합 우선)으로 정렬된다.
    """
    if isinstance(output_text, (bytes, bytearray)):
        text = bytes(output_text).decode("utf-8", errors="replace")
    elif isinstance(output_text, str):
        text = output_text
    else:
        return []

    poses: List[Dict[str, Any]] = []
    for line in text.splitlines():
        m = VINA_ROW_RE.match(line)
        if not m:
            continue
        rank_s, aff_s, lb_s, ub_s = m.groups()
        poses.append(
            {
                "rank": int(rank_s),
                "affinity": float(aff_s),
                "rmsd_lb": float(lb_s),
                "rmsd_ub": float(ub_s),
            }
        )
    poses.sort(key=lambda p: (p["affinity"], p["rank"]))
    return poses


def _run_vina_backend(
    receptor_pdbqt: str,
    ligand_pdbqt: str,
    center: Sequence[float],
    size: Sequence[float],
    *,
    vina_binary: str = "vina",
    exhaustiveness: int = 8,
    timeout: float = 300.0,
) -> Dict[str, Any]:
    """Vina 바이너리를 실행하고 표준 출력을 파싱한다 (실패 시 예외 전파)."""
    cx, cy, cz = (float(center[0]), float(center[1]), float(center[2]))
    sx, sy, sz = (float(size[0]), float(size[1]), float(size[2]))
    cmd = [
        vina_binary,
        "--receptor", receptor_pdbqt,
        "--ligand", ligand_pdbqt,
        "--center_x", str(cx), "--center_y", str(cy), "--center_z", str(cz),
        "--size_x", str(sx), "--size_y", str(sy), "--size_z", str(sz),
        "--exhaustiveness", str(int(exhaustiveness)),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    poses = parse_docking_output(combined)
    if proc.returncode != 0 and not poses:
        raise RuntimeError(f"vina exited with code {proc.returncode}: {(proc.stderr or '')[:500]}")
    return poses


def run_docking_simulation(
    receptor_coords: Sequence[Sequence[float]],
    ligand_coords: Sequence[Sequence[float]],
    *,
    center: Optional[Sequence[float]] = None,
    size: Optional[Sequence[float]] = None,
    backend: str = "auto",
    vina_binary: str = "vina",
    receptor_pdbqt: Optional[str] = None,
    ligand_pdbqt: Optional[str] = None,
    exhaustiveness: int = 8,
    timeout: float = 300.0,
    num_poses: int = 3,
) -> Dict[str, Any]:
    """도킹 시뮬레이션의 고수준 진입점 (플러거블·내결함성).

    backend="auto"면 Vina 바이너리 존재 시 vina, 없으면 internal로
    자동 선택한다. vina 경로 실패 시에도 internal로 안전 폴백한다.
    반환: {"ok": True, "backend": "internal"|"vina", "pocket": {...},
           "best_affinity": float, "poses": [...], "num_poses": int, ...}
    실패: {"ok": False, "error": str}
    """
    try:
        rec = _validate_coords(receptor_coords, "receptor_coords")
        lig = _validate_coords(ligand_coords, "ligand_coords")
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    try:
        pocket = calculate_binding_pocket(rec)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    use_center = list(center) if center is not None else pocket["center"]
    use_size = list(size) if size is not None else pocket["size"]
    try:
        use_center = [float(v) for v in use_center]
        use_size = [float(v) for v in use_size]
        if len(use_center) != 3 or len(use_size) != 3:
            raise ValueError("center/size must have 3 elements")
    except (TypeError, ValueError) as exc:
        return {"ok": False, "error": f"Invalid center/size: {exc}"}

    requested = (backend or "auto").lower()
    vina_available = shutil.which(vina_binary) is not None
    resolved = "internal"
    if requested in ("auto", "vina") and vina_available and receptor_pdbqt and ligand_pdbqt:
        resolved = "vina"
    elif requested == "vina" and not (vina_available and receptor_pdbqt and ligand_pdbqt):
        resolved = "internal"

    if resolved == "vina":
        try:
            assert receptor_pdbqt is not None and ligand_pdbqt is not None
            poses = _run_vina_backend(
                receptor_pdbqt, ligand_pdbqt, use_center, use_size,
                vina_binary=vina_binary, exhaustiveness=exhaustiveness, timeout=timeout,
            )
            best = min((p["affinity"] for p in poses), default=None)
            return {
                "ok": True,
                "backend": "vina",
                "pocket": {"center": use_center, "size": use_size},
                "best_affinity": best,
                "poses": poses,
                "num_poses": len(poses),
                "note": "computed by external vina binary",
            }
        except Exception as exc:
            resolved = "internal"
            fallback_reason = str(exc)
        else:
            fallback_reason = ""
    else:
        fallback_reason = (
            "vina binary or PDBQT inputs unavailable; using internal heuristic"
            if requested in ("auto", "vina") else "internal backend requested"
        )

    base = evaluate_affinity_heuristic(lig, rec)
    try:
        n_poses = max(1, int(num_poses))
    except (TypeError, ValueError):
        n_poses = 3
    poses = [
        {
            "rank": i + 1,
            "affinity": round(base["delta_g"] + 0.4 * i, 3),
            "rmsd_lb": round(0.0 if i == 0 else 0.8 * i, 3),
            "rmsd_ub": round(0.0 if i == 0 else 1.5 * i, 3),
        }
        for i in range(n_poses)
    ]
    best = min(p["affinity"] for p in poses)
    return {
        "ok": True,
        "backend": "internal",
        "pocket": {"center": use_center, "size": use_size},
        "best_affinity": best,
        "poses": poses,
        "num_poses": len(poses),
        "heuristic": base,
        "note": f"internal heuristic fallback ({fallback_reason})",
    }
