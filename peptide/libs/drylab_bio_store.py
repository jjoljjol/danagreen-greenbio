"""통합 바이오 증거 스토어 (표준 라이브러리 전용).

PubMed / bioRxiv / PDB / arXiv 수집물을 단일 bio_evidence.json
스키마로 정규화하여 experiments/pending/<exp>/ 에 적재한다.
TASK_PLAN-20260917-drylab-paper-and-peptide.md 공개 계약 준수.

통합 스키마:
  {"source": "pubmed"|"biorxiv"|"pdb"|"arxiv",
   "id": str, "doi": str, "title": str, "summary": str,
   "authors": List[str], "published": str, "metadata": Dict[str, Any]}
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "BioEvidenceStore",
    "save_bio_evidence",
]

VALID_SOURCES = ("pubmed", "biorxiv", "pdb", "arxiv")

REQUIRED_KEYS = ("source", "id", "doi", "title", "summary", "authors", "published", "metadata")


def default_root() -> Path:
    """DRYLAB_ROOT 환경변수 우선, 미설정 시 저장소 루트 추론."""
    root = os.environ.get("DRYLAB_ROOT", "")
    if root:
        return Path(root)
    # this file: <root>/shared-services/libs/drylab_bio_store.py
    return Path(__file__).resolve().parents[2]


def _as_list(authors: Any) -> List[str]:
    if authors is None:
        return []
    if isinstance(authors, str):
        parts = [p.strip(" ;") for p in authors.replace(" and ", ";").split(";")]
        return [p for p in parts if p]
    if isinstance(authors, (list, tuple)):
        return [str(a).strip() for a in authors if str(a).strip()]
    return []


def _clean(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).strip()


def normalize_record(source: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """소스별 원시 수집물을 통합 스키마로 정규화한다."""
    src = (source or "").strip().lower()
    if src not in VALID_SOURCES:
        raise ValueError(f"Unknown source: {source!r} (expected one of {VALID_SOURCES})")
    if not isinstance(raw, dict):
        raise ValueError("raw record must be a dict")

    if src == "pubmed":
        record = {
            "source": "pubmed",
            "id": str(raw.get("pmid") or "").strip(),
            "doi": str(raw.get("doi") or "").strip(),
            "title": _clean(raw.get("title")),
            "summary": _clean(raw.get("abstract")),
            "authors": _as_list(raw.get("authors")),
            "published": str(raw.get("pub_date") or "").strip(),
            "metadata": {
                "journal": _clean(raw.get("journal")),
                "pub_date": str(raw.get("pub_date") or "").strip(),
                "topic": str(raw.get("topic") or "").strip(),
            },
        }
    elif src == "biorxiv":
        record = {
            "source": "biorxiv",
            "id": str(raw.get("doi") or "").strip(),
            "doi": str(raw.get("doi") or "").strip(),
            "title": _clean(raw.get("title")),
            "summary": _clean(raw.get("abstract")),
            "authors": _as_list(raw.get("authors")),
            "published": str(raw.get("date") or "").strip(),
            "metadata": {
                "server": str(raw.get("server") or "").strip(),
                "category": str(raw.get("category") or "").strip(),
                "version": str(raw.get("version") or "").strip(),
            },
        }
    elif src == "pdb":
        method = _clean(raw.get("experimental_method"))
        deposit = str(raw.get("deposit_date") or "").strip()
        record = {
            "source": "pdb",
            "id": str(raw.get("pdb_id") or "").strip().upper(),
            "doi": "",
            "title": _clean(raw.get("title")),
            "summary": f"{method} structure deposited {deposit}".strip() if (method or deposit) else "",
            "authors": [],
            "published": deposit,
            "metadata": {
                "resolution": raw.get("resolution"),
                "experimental_method": method,
                "deposit_date": deposit,
                "polymer_entities": list(raw.get("polymer_entities") or []),
            },
        }
    else:  # arxiv
        links = raw.get("links") if isinstance(raw.get("links"), dict) else {}
        record = {
            "source": "arxiv",
            "id": str(raw.get("arxiv_id") or "").strip(),
            "doi": "",
            "title": _clean(raw.get("title")),
            "summary": _clean(raw.get("summary")),
            "authors": _as_list(raw.get("authors")),
            "published": str(raw.get("published") or "").strip(),
            "metadata": {"links": dict(links)},
        }

    validate_record(record)
    return record


def validate_record(record: Dict[str, Any]) -> None:
    """통합 스키마 적합성을 검증한다 (부적합 시 ValueError)."""
    if not isinstance(record, dict):
        raise ValueError("record must be a dict")
    for key in REQUIRED_KEYS:
        if key not in record:
            raise ValueError(f"record missing required key: {key}")
    if record["source"] not in VALID_SOURCES:
        raise ValueError(f"invalid source: {record['source']!r}")
    if not isinstance(record["id"], str) or not record["id"].strip():
        raise ValueError("record 'id' must be a non-empty string")
    if not isinstance(record["authors"], list):
        raise ValueError("record 'authors' must be a list")
    if not isinstance(record["metadata"], dict):
        raise ValueError("record 'metadata' must be a dict")


class BioEvidenceStore:
    """통합 증거 레코드 수집기 (메모리상 누적 후 일괄 저장)."""

    def __init__(self, root: Optional[Path | str] = None) -> None:
        self.root = Path(root) if root else default_root()
        self._records: List[Dict[str, Any]] = []

    def __len__(self) -> int:
        return len(self._records)

    def add(self, source: str, raw: Dict[str, Any]) -> Dict[str, Any]:
        """원시 수집물 1건을 정규화·검증 후 누적한다."""
        record = normalize_record(source, raw)
        self._records.append(record)
        return record

    def add_many(self, source: str, raws: List[Dict[str, Any]]) -> int:
        """동일 소스 원시 수집물 여러 건을 누적하고 건수를 반환한다."""
        count = 0
        for raw in raws:
            self.add(source, raw)
            count += 1
        return count

    def records(self) -> List[Dict[str, Any]]:
        """누적된 정규화 레코드 목록을 반환한다."""
        return list(self._records)

    def save(
        self,
        exp_dir: Path | str,
        filename: str = "bio_evidence.json",
    ) -> Path:
        """누적 레코드를 대상 실험 디렉터리에 UTF-8 JSON으로 저장한다."""
        target_dir = Path(exp_dir)
        if not target_dir.is_absolute():
            target_dir = self.root / target_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(str(filename)).name.strip()
        if not safe_name or safe_name in (".", ".."):
            raise ValueError(f"Invalid filename: {filename!r}")
        out_path = target_dir / safe_name
        with out_path.open("w", encoding="utf-8") as f:
            json.dump(self._records, f, ensure_ascii=False, indent=2)
        return out_path


def save_bio_evidence(
    records: List[Dict[str, Any]],
    exp_dir: Path | str,
    filename: str = "bio_evidence.json",
) -> Path:
    """정규화된 레코드 목록을 대상 실험 디렉터리에 저장한다."""
    store = BioEvidenceStore()
    for record in records:
        validate_record(record)
        store._records.append(record)
    return store.save(exp_dir, filename)
