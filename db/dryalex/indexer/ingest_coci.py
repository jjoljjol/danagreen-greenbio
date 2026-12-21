"""DryAlex OpenCitations COCI ingest — citation-graph edges into ``citations``.

Data source (proposal §3, 1st priority): OpenCitations COCI / OC Meta (CC0).

Two input modes (bulk runs inside the 1-shot Docker sandbox — Zero Host
Contamination; the CLI itself only touches the SQLite db file):

- ``--file <path.csv|csv.gz>``: COCI dump shard. Columns include ``citing``
  and ``cited`` (bare DOIs or ``https://doi.org/`` URLs; ``oci:``-prefixed
  non-DOI values are skipped, never fabricated into edges).
- ``--doi <doi>``: OpenCitations REST API
  (``opencitations.net/index/coci/api/v1``) ``references`` + ``citations``
  lookups for one DOI — transparent, single-DOI live ingest.
- ``--ledger-all``: batch ingest for every DOI reverse-ingested from
  ``evidence/`` (polite rate, per-DOI failures counted not fatal).

Every edge is stored with ``provenance='coci'`` (overridable via
``--provenance``). Invalid / self-loop pairs are skipped and counted.

CLI::

    python3 shared-services/dryalex/indexer/ingest_coci.py --file shard.csv.gz
    python3 shared-services/dryalex/indexer/ingest_coci.py --doi 10.1000/xyz
    python3 shared-services/dryalex/indexer/ingest_coci.py --ledger-all
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

# Allow `python3 indexer/ingest_coci.py` direct execution as well as
# package imports (`dryalex.indexer.ingest_coci`).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from store.db import (  # noqa: E402
        clean_doi,
        ensure_stub_work,
        get_connection,
        init_db,
        upsert_citation,
    )
except ImportError:  # noqa: E402
    from dryalex.store.db import (  # noqa: E402
        clean_doi,
        ensure_stub_work,
        get_connection,
        init_db,
        upsert_citation,
    )

try:
    from indexer.ingest_ledger import DOI_RE, collect_ledger_records  # noqa: E402
except ImportError:  # noqa: E402
    from dryalex.indexer.ingest_ledger import DOI_RE, collect_ledger_records  # noqa: E402

__all__ = [
    "COCI_API_BASE",
    "CociUnavailable",
    "iter_coci_pairs",
    "ingest_pairs",
    "ingest_file",
    "fetch_coci_for_doi",
    "ingest_doi",
    "ingest_ledger_all",
    "main",
]

COCI_API_BASE = "https://opencitations.net/index/coci/api/v1"
USER_AGENT = "DryLab-DryAlex/0.1"
DEFAULT_PROVENANCE = "coci"


class CociUnavailable(RuntimeError):
    """COCI transport/parse failure — distinct from 'no edges'."""


def _valid_pair(citing: Any, cited: Any) -> Optional[Tuple[str, str]]:
    """Normalize a candidate pair; None when unusable (never fabricated)."""
    a, b = clean_doi(citing), clean_doi(cited)
    if not a or not b or a == b:
        return None
    if not DOI_RE.match(a) or not DOI_RE.match(b):
        return None
    return (a, b)


def iter_coci_pairs(path: Any) -> Iterator[Tuple[str, str, int]]:
    """Yield ``(citing_doi, cited_doi, line_no)`` from a COCI CSV/CSV.gz file.

    Tolerates COCI dump headers (``citing``/``cited``) and minimal
    ``citing_doi,cited_doi`` headers. Rows missing either side are skipped.
    """
    p = Path(path)
    opener = gzip.open if p.suffix == ".gz" else open
    with opener(p, "rt", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            return
        cols = {c.strip().lower(): c for c in reader.fieldnames}
        citing_col = cols.get("citing") or cols.get("citing_doi")
        cited_col = cols.get("cited") or cols.get("cited_doi")
        if not citing_col or not cited_col:
            raise CociUnavailable(
                f"{p} has no citing/cited columns (found: {reader.fieldnames})"
            )
        for lineno, row in enumerate(reader, start=2):
            pair = _valid_pair(row.get(citing_col), row.get(cited_col))
            if pair:
                yield (pair[0], pair[1], lineno)


def ingest_pairs(
    pairs: Iterator[Tuple[str, str, int]],
    db_path: Any,
    provenance: str = DEFAULT_PROVENANCE,
) -> Dict[str, Any]:
    """Batch-upsert DOI pairs; returns honest counters."""
    init_db(db_path)
    conn = get_connection(db_path)
    inserted = duplicates = 0
    try:
        for citing, cited, _lineno in pairs:
            if upsert_citation(conn, citing, cited, provenance=provenance):
                inserted += 1
            else:
                duplicates += 1
    finally:
        conn.close()
    return {"inserted": inserted, "duplicates": duplicates,
            "provenance": provenance, "db": str(db_path)}


def ingest_file(
    path: Any,
    db_path: Any,
    provenance: str = DEFAULT_PROVENANCE,
) -> Dict[str, Any]:
    """Ingest one COCI CSV/CSV.gz shard file."""
    if not Path(path).exists():
        raise CociUnavailable(f"COCI file not found: {path}")
    stats = ingest_pairs(iter_coci_pairs(path), db_path, provenance)
    stats["file"] = str(path)
    return stats


def fetch_coci_for_doi(
    doi: str,
    *,
    timeout_s: int = 30,
    proxy: Optional[str] = None,
) -> List[Tuple[str, str]]:
    """Fetch (citing, cited) edges incident to ``doi`` via the COCI API."""
    norm = clean_doi(doi)
    if not norm or not DOI_RE.match(norm):
        raise ValueError(f"invalid DOI: {doi!r}")
    proxy = proxy if proxy is not None else (os.environ.get("DRYLAB_EGRESS_PROXY") or None)
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    pairs: List[Tuple[str, str]] = []
    for direction in ("references", "citations"):
        url = f"{COCI_API_BASE}/{direction}/{urllib.parse.quote(norm, safe='')}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with opener.open(req, timeout=timeout_s) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            raise CociUnavailable(f"COCI API HTTP {exc.code} for {norm}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise CociUnavailable(f"COCI API transport failure: {exc}") from exc
        for item in payload or []:
            if not isinstance(item, dict):
                continue
            pair = _valid_pair(item.get("citing"), item.get("cited"))
            if pair:
                pairs.append(pair)
    # Deduplicate while preserving order.
    seen: set = set()
    out: List[Tuple[str, str]] = []
    for pair in pairs:
        if pair not in seen:
            seen.add(pair)
            out.append(pair)
    return out


def ingest_doi(
    doi: str,
    db_path: Any,
    provenance: str = DEFAULT_PROVENANCE,
    **fetch_kwargs: Any,
) -> Dict[str, Any]:
    """Live-ingest COCI edges incident to one DOI.

    Edge endpoints without ``works`` metadata get minimal placeholder rows
    (INSERT-only, provenance-tagged) so the citations ⋈ works join never
    silently drops edges from expansion BFS.
    """
    edges = fetch_coci_for_doi(doi, **fetch_kwargs)
    init_db(db_path)
    conn = get_connection(db_path)
    works_ensured = 0
    try:
        for endpoint in dict.fromkeys([d for pair in edges for d in pair]):
            if ensure_stub_work(conn, endpoint, provenance=provenance):
                works_ensured += 1
    finally:
        conn.close()
    stats = ingest_pairs(((a, b, 0) for a, b in edges), db_path, provenance)
    stats["doi"] = clean_doi(doi)
    stats["fetched"] = len(edges)
    stats["works_ensured"] = works_ensured
    return stats


def _default_evidence_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "evidence"


def ingest_ledger_all(
    db_path: Any,
    evidence_dir: Any = None,
    provenance: str = DEFAULT_PROVENANCE,
    timeout_s: int = 10,
    sleep_s: float = 1.0,
) -> Dict[str, Any]:
    """Batch-ingest COCI edges for every ledger DOI (polite rate, honest log).

    Iterates all DOIs reverse-ingested from ``evidence/`` and calls
    :func:`ingest_doi` (references + citations) per DOI. Per-DOI failures
    are counted in ``failed`` — never fatal to the batch, never silent.
    """
    evidence = Path(evidence_dir) if evidence_dir else _default_evidence_dir()
    records = collect_ledger_records(evidence)
    dois = sorted({r["doi"] for r in records if r.get("doi")})
    aggregate: Dict[str, Any] = {
        "mode": "ledger-all",
        "dois_attempted": len(dois),
        "inserted": 0,
        "duplicates": 0,
        "works_ensured": 0,
        "failed": 0,
        "failures": [],
        "db": str(db_path),
    }
    import time as _time

    for i, doi in enumerate(dois):
        if i and sleep_s > 0:
            _time.sleep(sleep_s)  # OpenCitations polite rate
        try:
            stats = ingest_doi(doi, db_path, provenance, timeout_s=timeout_s)
        except (CociUnavailable, ValueError) as exc:
            aggregate["failed"] += 1
            aggregate["failures"].append({"doi": doi, "error": str(exc)})
            continue
        aggregate["inserted"] += stats.get("inserted", 0)
        aggregate["duplicates"] += stats.get("duplicates", 0)
        aggregate["works_ensured"] += stats.get("works_ensured", 0)
    return aggregate


def main(argv: Optional[List[str]] = None) -> int:
    try:
        from store.db import DEFAULT_DB_PATH as _default_db  # noqa: E402
    except ImportError:  # noqa: E402
        from dryalex.store.db import DEFAULT_DB_PATH as _default_db  # noqa: E402
    parser = argparse.ArgumentParser(description="DryAlex COCI citation ingest")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--file", default=None, help="COCI CSV or CSV.gz shard path")
    src.add_argument("--doi", default=None, help="Single DOI for live COCI API ingest")
    src.add_argument("--ledger-all", action="store_true",
                     help="Batch COCI ingest for every evidence ledger DOI")
    parser.add_argument("--db", default=str(_default_db), help="SQLite db path")
    parser.add_argument("--provenance", default=DEFAULT_PROVENANCE)
    parser.add_argument("--evidence-dir", default=None,
                        help="evidence directory (ledger-all mode)")
    parser.add_argument("--timeout", type=int, default=10,
                        help="COCI API timeout seconds (ledger-all mode)")
    parser.add_argument("--sleep", type=float, default=1.0,
                        help="Polite delay seconds between DOIs (ledger-all mode)")
    args = parser.parse_args(argv)
    try:
        if args.file:
            stats = ingest_file(args.file, args.db, args.provenance)
        elif args.ledger_all:
            stats = ingest_ledger_all(args.db, args.evidence_dir, args.provenance,
                                      timeout_s=args.timeout, sleep_s=args.sleep)
        else:
            stats = ingest_doi(args.doi, args.db, args.provenance)
    except (CociUnavailable, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
