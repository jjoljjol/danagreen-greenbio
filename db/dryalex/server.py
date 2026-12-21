"""DryAlex FastAPI server — OpenAlex-compatible works subset (:7390).

Consumed surface (``drylab_lit_discovery.OpenAlexSource``, unmodified)::

    1. GET /works/{W-id}                                  seed by id
    2. GET /works/doi:{doi}                               seed by DOI
    3. GET /works?search={query}                          seed by title
    4. GET /works?filter=locations.landing_page_url:...   seed by arXiv abs
    5. GET /works/{W-id}?select=id,related_works|referenced_works
    6. GET /works?filter=cites:{W-id}                     reverse citations
    +  GET /works?filter=openalex_id:{W1|W2|...}           batch resolve (≤50)

Switch: ``DRYLAB_OPENALEX_BASE=http://localhost:7390`` — no client change.

Invariants:

- Every served work carries ``data_provenance`` (never hidden).
- Misses are 404 / empty results — never fabricated records.
- DOI misses transparently fall back to Crossref live (tagged
  ``crossref_live_fallback`` + cached), unless ``DRYLAB_DISABLE_FALLBACK=1``.
- ``related_works`` is synthesized as references + cited_by (v1; OpenAlex's
  proprietary similarity score is out of scope — see proposal §7).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

try:
    from .client_fallback import FALLBACK_PROVENANCE, resolve_doi
    from .store.db import (
        DEFAULT_DB_PATH,
        clean_doi,
        get_cited_by,
        get_connection,
        get_referenced_ids,
        get_work_by_arxiv,
        get_work_by_doi,
        get_work_by_id,
        init_db,
        record_to_openalex,
        search_works,
    )
except ImportError:  # top-level execution (tests put dryalex/ itself on sys.path)
    from client_fallback import FALLBACK_PROVENANCE, resolve_doi
    from store.db import (
        DEFAULT_DB_PATH,
        clean_doi,
        get_cited_by,
        get_connection,
        get_referenced_ids,
        get_work_by_arxiv,
        get_work_by_doi,
        get_work_by_id,
        init_db,
        record_to_openalex,
        search_works,
    )

__all__ = ["app", "set_db_path", "resolve_db_path"]

PORT = 7390
MAX_BATCH_IDS = 50

_DB_PATH_OVERRIDE: Optional[str] = None


def set_db_path(path: Any) -> None:
    """Pin the backing SQLite file (tests use a tmp db). Pass None to clear."""
    global _DB_PATH_OVERRIDE
    _DB_PATH_OVERRIDE = str(path) if path else None


def resolve_db_path() -> str:
    if _DB_PATH_OVERRIDE:
        return _DB_PATH_OVERRIDE
    return os.environ.get("DRYLAB_DB_PATH") or os.environ.get("DRYALEX_DB_PATH") or str(DEFAULT_DB_PATH)


def _fallback_disabled() -> bool:
    return (os.environ.get("DRYLAB_DISABLE_FALLBACK") or "").strip() == "1"


app = FastAPI(title="DryAlex", version="0.1.0")


# ------------------------------------------------------------------ internals

def _conn():
    init_db(resolve_db_path())
    return get_connection(resolve_db_path())


def _related_works(conn, record: Dict[str, Any], limit: int = 50) -> List[str]:
    """Synthesize related = stored references + reverse citations (v1)."""
    related: List[str] = []
    seen: set = set()
    for wid in get_referenced_ids(record):
        if wid not in seen:
            seen.add(wid)
            related.append(wid)
    for row in get_cited_by(conn, str(record.get("id") or ""), limit=limit):
        wid = row.get("id")
        if wid and wid not in seen:
            seen.add(wid)
            related.append(wid)
    return related[: max(1, limit)]


def _serialize(conn, record: Dict[str, Any], select: Optional[str] = None) -> Dict[str, Any]:
    work = record_to_openalex(record)
    if select:
        fields = [f.strip() for f in select.split(",") if f.strip()]
        if "referenced_works" in fields:
            work["referenced_works"] = get_referenced_ids(record)
        if "related_works" in fields:
            work["related_works"] = _related_works(conn, record)
        picked = {k: work[k] for k in fields if k in work}
        # Provenance is always disclosed, even when not selected.
        picked.setdefault("data_provenance", work.get("data_provenance"))
        return picked
    # Default: full subset record + relation ids for graph consumers.
    work["referenced_works"] = get_referenced_ids(record)
    return work


def _lookup_doi(conn, doi: str) -> Optional[Dict[str, Any]]:
    row = get_work_by_doi(conn, doi)
    if row:
        return row
    if _fallback_disabled():
        return None
    conn.commit()  # release read state before the network round-trip
    try:
        return resolve_doi(doi, conn)
    except Exception:  # noqa: BLE001 — fallback must never 500 a lookup
        return None


def _parse_filter_clauses(raw: Optional[str]) -> List[tuple]:
    clauses: List[tuple] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part or ":" not in part:
            continue
        key, _, value = part.partition(":")
        clauses.append((key.strip(), value.strip()))
    return clauses


# --------------------------------------------------------------------- routes

@app.get("/")
def root() -> Dict[str, Any]:
    return {"service": "dryalex", "port": PORT,
            "compat": "openalex-works-subset",
            "invariants": ["zero-ledger-contamination", "provenance-always-disclosed"]}


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "service": "dryalex"}


COVERAGE_SCOPE = (
    "Domain-limited subset index: DryLab research domains (cultivated meat, "
    "peptides, bioreactors) plus ledger-frozen DOIs. NOT global coverage — "
    "OpenAlex serves ~250M works; DryAlex v1 serves only locally ingested "
    "records (local_ledger / coci / crossref_live_fallback). Unindexed "
    "queries transparently fall back to Crossref live (tagged) or 404; "
    "expansion BFS candidate pools are therefore narrower than OpenAlex live."
)


@app.get("/stats")
def stats() -> Dict[str, Any]:
    """Coverage-honesty metadata: record/edge counts + provenance breakdown.

    Lets auditors (and the Stage 4a gate) judge 'coverage concealment'
    against numbers instead of impressions.
    """
    conn = _conn()
    try:
        works_count = conn.execute("SELECT COUNT(*) AS n FROM works").fetchone()["n"]
        citations_count = conn.execute(
            "SELECT COUNT(*) AS n FROM citations").fetchone()["n"]
        provenance_breakdown = {
            r["data_provenance"]: r["n"]
            for r in conn.execute(
                "SELECT data_provenance, COUNT(*) AS n FROM works "
                "GROUP BY data_provenance")
        }
        citations_provenance_breakdown = {
            r["provenance"]: r["n"]
            for r in conn.execute(
                "SELECT provenance, COUNT(*) AS n FROM citations "
                "GROUP BY provenance")
        }
        return {
            "service": "dryalex",
            "works_count": int(works_count),
            "citations_count": int(citations_count),
            "provenance_breakdown": provenance_breakdown,
            "citations_provenance_breakdown": citations_provenance_breakdown,
            "coverage_scope": COVERAGE_SCOPE,
            "coverage_metrics": {
                "works": int(works_count),
                "citation_edges": int(citations_count),
                "indexed_dois": int(works_count),
            },
        }
    finally:
        conn.close()


@app.get("/works")
def list_works(
    search: Optional[str] = Query(default=None),
    filter: Optional[str] = Query(default=None),  # noqa: A002 — OpenAlex param name
    sort: Optional[str] = Query(default=None),
    select: Optional[str] = Query(default=None),
    per_page: Optional[int] = Query(default=None, alias="per-page"),
    per_page_us: Optional[int] = Query(default=None, alias="per_page"),
    page: int = Query(default=1, ge=1),
) -> Dict[str, Any]:
    limit = per_page if per_page is not None else per_page_us
    limit = 25 if limit is None else max(1, min(int(limit), 200))
    conn = _conn()
    try:
        clauses = _parse_filter_clauses(filter)
        results: List[Dict[str, Any]] = []

        if not clauses and search:
            # 3) title search
            results = [_serialize(conn, r, select)
                       for r in search_works(conn, search, limit=limit, sort=sort)]
        elif clauses:
            pool: Optional[List[Dict[str, Any]]] = None
            for key, value in clauses:
                if key == "openalex_id":
                    # batch resolve (≤50)
                    batch = [_serialize(conn, r, select)
                             for wid in value.split("|")[:MAX_BATCH_IDS]
                             if (r := get_work_by_id(conn, wid.strip()))]
                elif key == "cites":
                    # 6) reverse citations
                    batch = [_serialize(conn, r, select)
                             for r in get_cited_by(
                                 conn, value,
                                 limit=limit,
                                 sort_desc=(sort or "").strip() != "cited_by_count:asc")]
                elif key == "locations.landing_page_url":
                    # 4) arXiv abs landing
                    arxiv = value.split("arxiv.org/abs/")[-1].strip()
                    batch = [_serialize(conn, r, select)
                             for r in get_work_by_arxiv(conn, arxiv)[:limit]]
                else:
                    batch = []  # unknown filter: honest empty, never fabricated
                pool = batch if pool is None else [w for w in pool if w in batch]
            results = (pool or [])[:limit]
            if search and results:
                # Intersect title search when both are supplied.
                ids = {r["id"] for r in search_works(conn, search, limit=200)}
                results = [w for w in results if w.get("id") in ids]
        else:
            results = []
        return {"meta": {"count": len(results), "page": page, "per_page": limit},
                "results": results}
    finally:
        conn.close()


@app.get("/works/{work_id:path}")
def get_work(
    work_id: str,
    select: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    conn = _conn()
    try:
        if work_id.startswith("doi:"):
            # 2) DOI lookup (clean or URL form)
            row = _lookup_doi(conn, work_id[len("doi:"):])
            if row is None:
                raise HTTPException(status_code=404, detail="work not found")
            return _serialize(conn, row, select)
        # 1) + 5) id lookup, incl. select=id,related_works/referenced_works
        row = get_work_by_id(conn, work_id)
        if row is None:
            # A bare DOI passed as {work_id} (no doi: prefix) — try DOI, then fallback.
            if clean_doi(work_id) and "/" in work_id:
                row = _lookup_doi(conn, work_id)
            if row is None:
                raise HTTPException(status_code=404, detail="work not found")
        _ = FALLBACK_PROVENANCE  # re-export anchor for audit greps
        return _serialize(conn, row, select)
    finally:
        conn.close()


@app.exception_handler(404)
def _not_found(_request, _exc):  # type: ignore[no-untyped-def]
    # OpenAlex-compatible miss shape; OpenAlexSource maps 404 → None.
    return JSONResponse(status_code=404, content={"error": "not found"})


def run(host: str = "127.0.0.1", port: int = PORT) -> None:  # pragma: no cover
    import uvicorn

    try:
        uvicorn.run("dryalex.server:app", host=host, port=port)
    except Exception:  # top-level checkout without package context
        uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":  # pragma: no cover
    run()
