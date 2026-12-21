"""ai_m_ledger.py — AI 조립 기록 원장 (append-only JSONL).

뽑은 카드·만든 번역·통과한 게이트를 한 줄로 남긴다. 오염원장과 동일 역할:
왜 이 카드를 뽑았는지, 왜 이 번역을 했는지 추적 가능하게.

- 파일: evidence/AI-M-LEDGER.jsonl (git 추적, MANIFEST 앵커 대상)
- 1행 = 1결정. 수정·삭제 금지, 추가만.
- sha256 체인: 각 행이 이전 행의 sha를 품어 순서 위조를 막는다.
- ode_picker.ledger_reason()의 반환을 그대로 받아 기록한다 (뽑기→원장 연결).
"""

from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_LEDGER_PATH = REPO_ROOT / "evidence" / "AI-M-LEDGER.jsonl"


def _utcnow() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def content_hash(payload: Dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _read_lines(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def ensure_ledger(path: Optional[Path] = None) -> Path:
    """원장 파일이 없으면 genesis 행으로 생성. 있으면 손대지 않는다."""
    p = Path(path) if path is not None else DEFAULT_LEDGER_PATH
    if p.exists():
        return p
    if not p.parent.exists():
        raise FileNotFoundError(f"ledger parent dir missing: {p.parent}")
    genesis_core = {
        "id": "AI-M-LEDGER-0000",
        "genesis": True,
        "schema": "AI-M-LEDGER/v1",
        "note": "AI 조립 결정 원장. 1행=1결정, append-only. 오염원장과 동일 역할.",
    }
    genesis = dict(genesis_core, timestamp_utc=_utcnow(), prev_sha256="GENESIS")
    genesis["sha256"] = content_hash({k: v for k, v in genesis.items() if k != "sha256"})
    p.write_text(json.dumps(genesis, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def record_pick(
    question: str,
    condition: Dict[str, Any],
    chosen_card: str,
    stage1_dropped: Optional[List[Dict[str, Any]]] = None,
    verify_note: str = "",
    translation: Optional[Dict[str, Any]] = None,
    gates: Optional[Dict[str, Any]] = None,
    origin: str = "estimated",
    analysis: Optional[Dict[str, Any]] = None,
    path: Optional[Path] = None,
) -> Tuple[str, Dict[str, Any]]:
    """뽑기 1건을 원장에 기록. (entry_id, entry) 반환.

    `stage1_dropped`/`verify_note`는 ode_picker.stage1_filter/verify_pick의
    반환을 그대로 넘기면 된다 (뽑기→원장 연결점).
    """
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must be a non-empty string")
    if not isinstance(chosen_card, str) or not chosen_card.strip():
        raise ValueError("chosen_card must be a non-empty string")
    p = ensure_ledger(path)
    rows = _read_lines(p)
    prev = rows[-1].get("sha256", "GENESIS") if rows else "GENESIS"
    entry_id = f"AI-M-LEDGER-{len(rows):04d}"
    entry: Dict[str, Any] = {
        "id": entry_id,
        "timestamp_utc": _utcnow(),
        "question": question.strip(),
        "condition": dict(condition or {}),
        "chosen_card": chosen_card.strip(),
        "stage1_dropped": list(stage1_dropped or []),
        "verify": verify_note,
        "translation": translation,
        "gates": gates or {},
        "origin": origin,
        "prev_sha256": prev,
    }
    if analysis is not None:
        # Optional: dataset profile / analysis request / card search, when the
        # job starts from a dataset instead of a hand-written condition.
        entry["analysis"] = analysis
    entry["sha256"] = content_hash({k: v for k, v in entry.items() if k != "sha256"})
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry_id, entry


def record_from_pick_reason(
    pick_reason: Dict[str, Any],
    condition: Dict[str, Any],
    path: Optional[Path] = None,
    **extra: Any,
) -> Tuple[str, Dict[str, Any]]:
    """ode_picker.ledger_reason() 반환을 원장에 직결하는 어댑터."""
    return record_pick(
        question=pick_reason.get("question", ""),
        condition=condition,
        chosen_card=pick_reason.get("picked", ""),
        stage1_dropped=pick_reason.get("stage1_dropped", []),
        verify_note=pick_reason.get("verify", ""),
        path=path,
        **extra,
    )


def verify_chain(path: Optional[Path] = None) -> Tuple[bool, str]:
    """sha256 체인 검증. (ok, reason) 반환."""
    p = Path(path) if path is not None else DEFAULT_LEDGER_PATH
    rows = _read_lines(p)
    prev = "GENESIS"
    for i, row in enumerate(rows):
        if row.get("prev_sha256") != prev:
            return False, f"row {i} ({row.get('id')}): prev_sha256 mismatch"
        core = {k: v for k, v in row.items() if k != "sha256"}
        if content_hash(core) != row.get("sha256"):
            return False, f"row {i} ({row.get('id')}): sha256 mismatch (tampered?)"
        prev = row.get("sha256", "")
    return True, f"{len(rows)} rows chained OK"
