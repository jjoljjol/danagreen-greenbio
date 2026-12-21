"""DryAlex ledger reverse ingest — seed the local index from verified DOIs.

Source: ``evidence/`` JSON files (already fact-check gated upstream).
Every upserted work is marked ``data_provenance = "local_ledger"``.

- Discovery proposer only: this populates *candidates*; ledger admission
  still requires the Stage 0 live gate. Ingesting the ledger back into the
  discovery index does not make DryAlex an identity authority.
- Extraction is recursive: any dict carrying a valid ``doi`` plus a title-ish
  field is collected, tolerating ``results``/``records``/``works`` wrappers
  and nested ``discovery`` blocks.

CLI::

    python3 shared-services/dryalex/indexer/ingest_ledger.py [--db PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

# Allow `python3 indexer/ingest_ledger.py` direct execution as well as
# package imports (`dryalex.indexer.ingest_ledger`).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from store.db import (  # noqa: E402
        DEFAULT_DB_PATH,
        clean_doi,
        get_connection,
        init_db,
        upsert_work,
    )
except ImportError:  # noqa: E402
    from dryalex.store.db import (  # noqa: E402
        DEFAULT_DB_PATH,
        clean_doi,
        get_connection,
        init_db,
        upsert_work,
    )

DRYALEX_ID_PREFIX = "https://dryalex.local/works/"
OPENALEX_ID_PREFIX = "https://openalex.org/"

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.IGNORECASE)


def mint_dryalex_id(doi: str) -> str:
    """Stable local id derived from the normalized DOI (no collision with W-ids)."""
    digest = hashlib.sha1(doi.strip().lower().encode("utf-8")).hexdigest()[:12]
    return f"{DRYALEX_ID_PREFIX}{digest}"


def _openalex_url(openalex_id: Any) -> Optional[str]:
    if not openalex_id:
        return None
    token = str(openalex_id).strip().rsplit("/", 1)[-1].upper()
    if re.fullmatch(r"W\d+", token):
        return f"{OPENALEX_ID_PREFIX}{token}"
    return None


def _as_year(value: Any) -> Optional[int]:
    try:
        year = int(str(value).strip()[:4])
    except (TypeError, ValueError, AttributeError):
        return None
    return year if 1500 <= year <= 2100 else None


def _as_authorships(authors: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(authors, str):
        authors = [a.strip() for a in re.split(r"\s+and\s+|;", authors) if a.strip()]
    if not isinstance(authors, list):
        return out
    for i, entry in enumerate(authors):
        if isinstance(entry, dict):
            name = ((entry.get("author") or {}) if isinstance(entry.get("author"), dict)
                    else {}).get("display_name") or entry.get("display_name") or entry.get("name")
        else:
            name = str(entry).strip()
        if name:
            position = "first" if i == 0 else "middle"
            out.append({"author": {"display_name": str(name).strip()},
                        "author_position": position})
    return out


def normalize_ledger_entry(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Convert one ledger-ish dict to a works record, or None if not usable."""
    doi = clean_doi(item.get("doi"))
    if not doi or not DOI_RE.match(doi):
        return None
    title = str(item.get("title") or item.get("discovered_title") or "").strip()
    if not title:
        return None
    openalex_id = _openalex_url(item.get("openalex_id"))
    work_id = openalex_id or mint_dryalex_id(doi)
    year = (_as_year(item.get("year")) or _as_year(item.get("publication_year"))
            or _as_year((item.get("discovery") or {}).get("year") if isinstance(item.get("discovery"), dict) else None))
    cited = item.get("cited_by_count")
    if cited is None:
        cited = ((item.get("discovery") or {}).get("discovered_cited_by_count")
                 if isinstance(item.get("discovery"), dict) else None)
    if cited is None:
        cited = item.get("citation_count")
    try:
        cited_by_count = max(0, int(cited)) if cited is not None else 0
    except (TypeError, ValueError):
        cited_by_count = 0
    authorships = _as_authorships(item.get("authors") or item.get("author"))
    venue = str(item.get("venue") or item.get("journal") or "").strip()
    landing = f"https://doi.org/{doi}"
    primary_location = {"landing_page_url": landing, "pdf_url": None,
                        "source": {"display_name": venue or None},
                        "is_oa": False}
    return {
        "id": work_id,
        "doi": doi,
        "title": title,
        "publication_year": year,
        "cited_by_count": cited_by_count,
        "type": str(item.get("type") or "article"),
        "authorships": authorships,
        "primary_location": primary_location,
        "open_access": {"is_oa": False, "oa_status": "closed"},
        "best_oa_location": None,
        "referenced_works": [],
        "data_provenance": "local_ledger",
    }


def iter_candidate_dicts(node: Any) -> Iterator[Dict[str, Any]]:
    """Recursively yield dicts that look like bibliographic records."""
    if isinstance(node, dict):
        if node.get("doi"):
            yield node
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from iter_candidate_dicts(value)
    elif isinstance(node, list):
        for entry in node:
            if isinstance(entry, (dict, list)):
                yield from iter_candidate_dicts(entry)


def collect_ledger_records(evidence_dir: Path) -> List[Dict[str, Any]]:
    """Scan ``*.json`` under ``evidence_dir``; return normalized work records."""
    records: List[Dict[str, Any]] = []
    seen: set = set()
    files = sorted(Path(evidence_dir).rglob("*.json"))
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        for candidate in iter_candidate_dicts(payload):
            try:
                record = normalize_ledger_entry(candidate)
            except Exception:  # noqa: BLE001 — one bad entry must not abort ingest
                continue
            if record is None:
                continue
            key = record["doi"]
            if key in seen:
                continue
            seen.add(key)
            records.append(record)
    return records


def ingest_ledger(
    evidence_dir: Any = None,
    db_path: Any = DEFAULT_DB_PATH,
) -> Dict[str, Any]:
    """Run ledger reverse ingest; returns ``{files, extracted, upserted}`` stats."""
    root = Path(__file__).resolve().parents[3]
    evidence = Path(evidence_dir) if evidence_dir else (root / "evidence")
    init_db(db_path)
    records = collect_ledger_records(evidence)
    conn = get_connection(db_path)
    upserted = 0
    try:
        for record in records:
            upsert_work(conn, record)
            upserted += 1
    finally:
        conn.close()
    files = len(list(Path(evidence).rglob("*.json"))) if Path(evidence).exists() else 0
    return {"files": files, "extracted": len(records), "upserted": upserted,
            "db": str(db_path)}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="DryAlex ledger reverse ingest")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite db path")
    parser.add_argument("--evidence", default=None, help="evidence directory")
    args = parser.parse_args(argv)
    stats = ingest_ledger(evidence_dir=args.evidence, db_path=args.db)
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
