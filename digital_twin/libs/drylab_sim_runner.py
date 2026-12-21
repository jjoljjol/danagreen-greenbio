"""시뮬레이션 실험 파이프라인 및 불변 증거 연계 (표준 라이브러리 전용).

TASK_PLAN-20260916-drylab-biophysics-sim.md 공개 계약 준수.
`run_simulation_experiment`는 도킹 시뮬레이션을 실행하고 산출물을
`evidence/`에 SHA-256 해시와 함께 고정 저장한 뒤, 랩노트에
물리 지표를 best-effort로 기록한다 (랩노트 실패는 실험을 깨뜨리지 않는다).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import drylab_docking

__all__ = [
    "run_simulation_experiment",
    "save_evidence_artifact",
    "compute_sha256",
]

EVIDENCE_REL = Path("evidence")


def default_root() -> Path:
    """DRYLAB_ROOT 환경변수 우선, 미설정 시 저장소 루트 추론."""
    root = os.environ.get("DRYLAB_ROOT", "")
    if root:
        return Path(root)
    # this file: <root>/shared-services/libs/drylab_sim_runner.py
    return Path(__file__).resolve().parents[2]


def resolve_evidence_dir(evidence_dir: Optional[Path | str] = None) -> Path:
    """증거 디렉터리 결정: 인자 > DRYLAB_EVIDENCE_DIR > <root>/evidence."""
    if evidence_dir:
        return Path(evidence_dir)
    env = os.environ.get("DRYLAB_EVIDENCE_DIR", "")
    if env:
        return Path(env)
    return default_root() / EVIDENCE_REL


def _sanitize_filename(filename: str) -> str:
    base = Path(str(filename)).name.strip()
    if not base or base in (".", ".."):
        raise ValueError(f"Invalid filename: {filename!r}")
    return base


def _to_bytes(artifact: Any) -> bytes:
    if isinstance(artifact, (bytes, bytearray)):
        return bytes(artifact)
    if isinstance(artifact, str):
        return artifact.encode("utf-8")
    try:
        return json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Artifact is not JSON-serializable: {exc}") from exc


def compute_sha256(file_path: Path | str) -> str:
    """파일 바이트의 SHA-256 hexdigest.

    증거가 다른 산출물(리포트 등)의 해시를 동결할 때 쓴다. 감사 도구가 동일
    규약으로 대조하므로 바이트 단위 원본 해시여야 한다(정규화·재직렬화 금지).
    """
    digest = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_evidence_artifact(
    artifact: Any,
    filename: str,
    *,
    evidence_dir: Optional[Path | str] = None,
    exclusive: bool = False,
) -> Dict[str, Any]:
    """산출물을 증거 디렉터리에 저장하고 SHA-256 해시를 함께 반환한다.

    반환: {"ok": True, "path": str, "sha256": str,
           "size_bytes": int, "filename": str}
    실패: {"ok": False, "error": str}
    """
    try:
        safe_name = _sanitize_filename(filename)
        target_dir = resolve_evidence_dir(evidence_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        payload = _to_bytes(artifact)
        out_path = target_dir / safe_name
        if exclusive:
            # Stage in the same directory, then hard-link atomically. Unlike an
            # exists()-then-write check, os.link cannot replace a concurrent file.
            staged_path = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb", dir=target_dir, prefix=f".{safe_name}.", delete=False
                ) as staged:
                    staged_path = Path(staged.name)
                    staged.write(payload)
                    staged.flush()
                    os.fsync(staged.fileno())
                os.link(staged_path, out_path)
            finally:
                if staged_path is not None:
                    staged_path.unlink(missing_ok=True)
        else:
            out_path.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        return {
            "ok": True,
            "path": str(out_path),
            "sha256": digest,
            "size_bytes": len(payload),
            "filename": safe_name,
        }
    except (ValueError, OSError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _record_labnote_best_effort(
    title: str,
    summary: str,
    metrics: Dict[str, Any],
    labnote_root: Optional[Path | str],
    repro_command: str,
) -> Dict[str, Any]:
    try:
        from drylab_labnote import DrylabLabnote

        engine = DrylabLabnote(root=Path(labnote_root) if labnote_root else None)
        rec = engine.record(
            title,
            "biophysics-sim",
            summary,
            author="OpenCode",
            metrics=metrics,
            repro_command=repro_command,
        )
        return {"recorded": True, **rec}
    except Exception as exc:
        return {"recorded": False, "error": f"{type(exc).__name__}: {exc}"}


def run_simulation_experiment(
    *,
    exp_name: str,
    receptor_coords: Sequence[Sequence[float]],
    ligand_coords: Sequence[Sequence[float]],
    backend: str = "auto",
    evidence_dir: Optional[Path | str] = None,
    labnote_root: Optional[Path | str] = None,
    record_labnote: bool = True,
    repro_command: str = "python3 -m pytest tests/test_biophysics_sim.py -q",
) -> Dict[str, Any]:
    """도킹 시뮬레이션 실험 1건을 실행·증거고정·랩노트까지 일괄 수행한다.

    반환: {"ok": True, "experiment": str, "best_affinity": float,
           "backend": str, "evidence": {...}|None, "labnote": {...}}
    실패: {"ok": False, "error": str, "experiment": str,
           "evidence": None, "labnote": {"recorded": False}}
    """
    name = (exp_name or "").strip()
    if not name:
        return {
            "ok": False,
            "error": "exp_name must be a non-empty string",
            "experiment": "",
            "evidence": None,
            "labnote": {"recorded": False},
        }

    docking = drylab_docking.run_docking_simulation(
        receptor_coords, ligand_coords, backend=backend
    )
    if not docking.get("ok"):
        return {
            "ok": False,
            "error": docking.get("error", "Docking simulation failed"),
            "experiment": name,
            "evidence": None,
            "labnote": {"recorded": False},
        }

    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    payload = {
        "experiment": name,
        "backend": docking.get("backend"),
        "best_affinity": docking.get("best_affinity"),
        "num_poses": docking.get("num_poses"),
        "poses": docking.get("poses"),
        "pocket": docking.get("pocket"),
        "created_at": created_at,
        "inputs": {
            "num_receptor_atoms": len(list(receptor_coords)),
            "num_ligand_atoms": len(list(ligand_coords)),
        },
    }

    safe_name = _sanitize_filename(name)
    evidence = save_evidence_artifact(
        payload, f"{safe_name}_docking.json", evidence_dir=evidence_dir
    )

    metrics = {
        "best_affinity_kcal_mol": docking.get("best_affinity"),
        "backend": docking.get("backend"),
        "num_poses": docking.get("num_poses"),
    }
    if record_labnote:
        summary = (
            f"도킹 시뮬레이션 '{name}' 완료 "
            f"(backend={docking.get('backend')}, "
            f"best_affinity={docking.get('best_affinity')} kcal/mol)."
        )
        labnote: Dict[str, Any] = _record_labnote_best_effort(
            f"도킹 시뮬레이션: {name}", summary, metrics, labnote_root, repro_command
        )
    else:
        labnote = {"recorded": False, "reason": "record_labnote=False"}

    return {
        "ok": True,
        "experiment": name,
        "best_affinity": docking.get("best_affinity"),
        "backend": docking.get("backend"),
        "evidence": evidence if evidence.get("ok") else None,
        "evidence_error": None if evidence.get("ok") else evidence.get("error"),
        "labnote": labnote,
    }
