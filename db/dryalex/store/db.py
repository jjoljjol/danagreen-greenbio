"""DryAlex SQLite store — works / citations / titles FTS5.

Spec: ``control/dryalex_spec.json`` §storage.

- Engine: sqlite3 (stdlib only), WAL journal mode, ``synchronous = NORMAL``.
- Tables: ``works``, ``citations``, virtual ``titles_fts`` (FTS5).
- Every served record carries ``data_provenance`` (``local_ledger`` |
  ``crossref_live_fallback`` | ``opencitations`` | ``test`` …) — never hidden.

Ponytail: stdlib only; no fabrication — lookup misses return ``None``/``[]``,
callers decide whether a transparent live fallback is allowed.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

_LIBS_DIR = Path(__file__).resolve().parents[2] / "libs"
if str(_LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(_LIBS_DIR))

from drylab_db_guard import connect_guarded, load_schema_sql  # noqa: E402

__all__ = [
    "DEFAULT_DB_PATH",
    "SCHEMA_VERSION",
    "clean_doi",
    "get_connection",
    "init_db",
    "upsert_work",
    "upsert_citation",
    "get_work_by_id",
    "get_work_by_doi",
    "search_works",
    "get_work_by_arxiv",
    "get_cited_by",
    "get_referenced_ids",
    "record_to_openalex",
    "synthetic_edge_stub",
    "ensure_stub_work",
    "count_works",
]

SCHEMA_VERSION = 1

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "dryalex.db"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_doi(raw: Any) -> Optional[str]:
    """Normalize a DOI: strip URL prefix, whitespace, lowercase."""
    if not raw:
        return None
    doi = str(raw).strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.IGNORECASE)
    doi = doi.strip().rstrip(".")
    return doi.lower() or None


def get_connection(
    db_path: Any = DEFAULT_DB_PATH,
    *,
    init_if_empty: bool = False,
) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory + WAL pragmas + schema guard."""
    target = DEFAULT_DB_PATH if db_path is None else db_path
    return connect_guarded(
        target,
        "dryalex",
        row_factory=sqlite3.Row,
        wal=True,
        synchronous_normal=True,
        foreign_keys=True,
        init_if_empty=init_if_empty,
    )


def init_db(db_path: Any = DEFAULT_DB_PATH) -> Path:
    """Create works / citations / titles_fts tables + indices (idempotent)."""
    path = Path(db_path)
    conn = get_connection(path, init_if_empty=True)
    try:
        conn.executescript(load_schema_sql("dryalex"))
        conn.commit()
    finally:
        conn.close()
    return path


# ------------------------------------------------------------------ helpers

def _as_json(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _row_to_record(row: sqlite3.Row) -> Dict[str, Any]:
    return dict(row)


# ------------------------------------------------------------------- writes

def upsert_work(conn: sqlite3.Connection, record: Dict[str, Any]) -> Dict[str, Any]:
    """Insert or replace a work row; keep ``titles_fts`` in sync.

    Required keys: ``id``, ``title``, ``data_provenance``. ``doi`` normalized.
    Preserves the original ``created_at`` on conflict.
    """
    work_id = str(record.get("id") or "").strip()
    title = str(record.get("title") or "").strip()
    provenance = str(record.get("data_provenance") or "").strip()
    if not work_id or not title or not provenance:
        raise ValueError("upsert_work requires id, title, data_provenance")
    doi = clean_doi(record.get("doi"))
    now = _utcnow()
    existing = conn.execute("SELECT created_at FROM works WHERE id = ?", (work_id,)).fetchone()
    created_at = existing["created_at"] if existing else now
    conn.execute(
        """
        INSERT INTO works (id, doi, title, publication_year, cited_by_count, type,
            authorships_json, primary_location_json, open_access_json,
            best_oa_location_json, referenced_works_json,
            data_provenance, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            doi=excluded.doi, title=excluded.title,
            publication_year=excluded.publication_year,
            cited_by_count=excluded.cited_by_count, type=excluded.type,
            authorships_json=excluded.authorships_json,
            primary_location_json=excluded.primary_location_json,
            open_access_json=excluded.open_access_json,
            best_oa_location_json=excluded.best_oa_location_json,
            referenced_works_json=excluded.referenced_works_json,
            data_provenance=excluded.data_provenance, updated_at=excluded.updated_at
        """,
        (
            work_id, doi, title,
            record.get("publication_year"),
            record.get("cited_by_count", 0) or 0,
            record.get("type", "article") or "article",
            _as_json(record.get("authorships") if "authorships" in record
                     else record.get("authorships_json")),
            _as_json(record.get("primary_location") if "primary_location" in record
                     else record.get("primary_location_json")),
            _as_json(record.get("open_access") if "open_access" in record
                     else record.get("open_access_json")),
            _as_json(record.get("best_oa_location") if "best_oa_location" in record
                     else record.get("best_oa_location_json")),
            _as_json(record.get("referenced_works") if "referenced_works" in record
                     else record.get("referenced_works_json")),
            provenance, created_at, now,
        ),
    )
    # FTS sync: delete stale entry, insert fresh.
    conn.execute("DELETE FROM titles_fts WHERE work_id = ?", (work_id,))
    conn.execute("INSERT INTO titles_fts (title, work_id) VALUES (?, ?)", (title, work_id))
    conn.commit()
    row = conn.execute("SELECT * FROM works WHERE id = ?", (work_id,)).fetchone()
    return _row_to_record(row)


def upsert_citation(
    conn: sqlite3.Connection,
    citing_doi: str,
    cited_doi: str,
    provenance: str = "local_ledger",
) -> bool:
    """Insert a citation edge (normalized DOIs). Returns True if inserted."""
    citing = clean_doi(citing_doi)
    cited = clean_doi(cited_doi)
    if not citing or not cited or citing == cited:
        return False
    cur = conn.execute(
        "INSERT OR IGNORE INTO citations (citing_doi, cited_doi, provenance, created_at)"
        " VALUES (?, ?, ?, ?)",
        (citing, cited, provenance, _utcnow()),
    )
    conn.commit()
    return cur.rowcount > 0


# -------------------------------------------------------------------- reads

def get_work_by_id(conn: sqlite3.Connection, work_id: str) -> Optional[Dict[str, Any]]:
    """Resolve by OpenAlex W-id, full URL id, or dryalex id (case-insensitive)."""
    ident = (work_id or "").strip()
    if not ident:
        return None
    # Exact match first.
    row = conn.execute("SELECT * FROM works WHERE id = ?", (ident,)).fetchone()
    if row:
        return _row_to_record(row)
    short = ident.rsplit("/", 1)[-1]
    row = conn.execute(
        "SELECT * FROM works WHERE lower(id) = lower(?)"
        " OR lower(id) LIKE lower(?) ESCAPE '\\' OR lower(id) = lower(?)",
        (short, "%/" + short.replace("%", "\\%").replace("_", "\\_"), ident),
    ).fetchone()
    return _row_to_record(row) if row else None


def get_work_by_doi(conn: sqlite3.Connection, doi: str) -> Optional[Dict[str, Any]]:
    norm = clean_doi(doi)
    if not norm:
        return None
    row = conn.execute(
        "SELECT * FROM works WHERE lower(doi) = ?", (norm,)
    ).fetchone()
    return _row_to_record(row) if row else None


def _fts_escape(query: str) -> str:
    # Quote each token for FTS5 phrase-safe prefix matching.
    tokens = re.findall(r"[A-Za-z0-9\u00c0-\U0001f64f]+", query or "")
    if not tokens:
        return ""
    return " ".join(f'"{t}"*' for t in tokens)


def search_works(
    conn: sqlite3.Connection,
    query: str,
    limit: int = 25,
    sort: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """FTS5 title search with LIKE fallback; honors cited_by_count:desc sort."""
    limit = max(1, min(int(limit or 25), 200))
    order = "w.cited_by_count DESC" if (sort or "").strip() == "cited_by_count:desc" else "rank"
    rows: Sequence[sqlite3.Row] = []
    fts_q = _fts_escape(query)
    if fts_q:
        try:
            rows = conn.execute(
                f"SELECT w.* FROM titles_fts f JOIN works w ON w.id = f.work_id"
                f" WHERE titles_fts MATCH ? ORDER BY {order} LIMIT ?",
                (fts_q, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
    if not rows:
        like = f"%{(query or '').strip()}%"
        rows = conn.execute(
            "SELECT * FROM works WHERE title LIKE ? ORDER BY cited_by_count DESC LIMIT ?",
            (like, limit),
        ).fetchall()
    return [_row_to_record(r) for r in rows]


def get_work_by_arxiv(conn: sqlite3.Connection, arxiv_id: str) -> List[Dict[str, Any]]:
    """Resolve works whose landing/pdf URL carries the arXiv abs id."""
    arxiv = (arxiv_id or "").strip().lower()
    arxiv = re.sub(r"^arxiv:\s*", "", arxiv)
    arxiv = arxiv.split("v")[0] if re.fullmatch(r"\d{4}\.\d{4,5}v\d+", arxiv) else arxiv
    if not re.fullmatch(r"\d{4}\.\d{4,5}", arxiv):
        return []
    needle = f"%arxiv.org/abs/{arxiv}%"
    rows = conn.execute(
        "SELECT * FROM works WHERE lower(primary_location_json) LIKE ?"
        " OR lower(best_oa_location_json) LIKE ? ORDER BY cited_by_count DESC LIMIT 5",
        (needle, needle),
    ).fetchall()
    return [_row_to_record(r) for r in rows]


def get_cited_by(
    conn: sqlite3.Connection,
    work_id: str,
    limit: int = 20,
    sort_desc: bool = True,
) -> List[Dict[str, Any]]:
    """Reverse citation lookup: works citing ``work_id`` (via DOI edge).

    LEFT JOIN: citation edges whose citing work has no ``works`` metadata
    yet (e.g. fresh COCI edges) are NOT dropped — they are returned as
    synthetic edge-stub records so expansion BFS can capture every edge DOI
    as a candidate immediately. Stubs carry the edge provenance and are
    always distinguishable from indexed records (``W-edge-`` id namespace).
    """
    target = get_work_by_id(conn, work_id)
    target_doi = (target or {}).get("doi")
    if not target_doi:
        # Maybe the caller passed a bare DOI.
        norm = clean_doi(work_id)
        if norm:
            target_doi = norm
    if not target_doi:
        return []
    order = "DESC" if sort_desc else "ASC"
    rows = conn.execute(
        "SELECT w.*, c.citing_doi AS edge_citing_doi, c.provenance AS edge_provenance"
        " FROM citations c"
        " LEFT JOIN works w ON lower(w.doi) = lower(c.citing_doi)"
        " WHERE lower(c.cited_doi) = lower(?)"
        f" ORDER BY COALESCE(w.cited_by_count, 0) {order} LIMIT ?",
        (str(target_doi).lower(), max(1, min(int(limit or 20), 200))),
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        if r["id"] is None:
            out.append(synthetic_edge_stub(
                r["edge_citing_doi"], provenance=r["edge_provenance"] or "coci"))
        else:
            out.append(_row_to_record(r))
    return out


def synthetic_edge_stub(citing_doi: Any, provenance: str = "coci") -> Dict[str, Any]:
    """Build a row-shaped stub for an edge whose citing work is unindexed.

    Row-shaped (bare DOI, JSON columns) so it flows through the standard
    ``record_to_openalex`` serializer into a valid OpenAlex work dict.
    Never inserted into ``works`` — use ``ensure_stub_work`` for that.
    """
    c_doi = (clean_doi(citing_doi) or str(citing_doi or "").strip().lower())
    c_prov = provenance or "coci"
    hash_suffix = hashlib.sha256(c_doi.lower().encode()).hexdigest()[:12]
    now = _utcnow()
    return {
        "id": f"https://dryalex.local/works/W-edge-{hash_suffix}",
        "doi": c_doi,
        "title": f"Citing Work: {c_doi}",
        "publication_year": None,
        "cited_by_count": 0,
        "type": "article",
        "authorships_json": "[]",
        "primary_location_json": None,
        "open_access_json": None,
        "best_oa_location_json": None,
        "referenced_works_json": "[]",
        "data_provenance": c_prov,
        "created_at": now,
        "updated_at": now,
    }


def ensure_stub_work(
    conn: sqlite3.Connection,
    doi: Any,
    provenance: str = "coci",
) -> Optional[Dict[str, Any]]:
    """Insert a minimal placeholder ``works`` row for ``doi`` if DOI-absent.

    INSERT-only (never overwrites rich records): the placeholder id uses the
    same ``mint_dryalex_id`` scheme as ledger ingest, so a later ledger or
    fallback ingest of the same DOI cleanly enriches it in place instead of
    colliding on the UNIQUE(doi) constraint.
    """
    norm = clean_doi(doi)
    if not norm:
        return None
    existing = conn.execute(
        "SELECT * FROM works WHERE lower(doi) = ?", (norm,)).fetchone()
    if existing:
        return _row_to_record(existing)
    digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]
    now = _utcnow()
    conn.execute(
        "INSERT INTO works (id, doi, title, publication_year, cited_by_count, type,"
        " authorships_json, primary_location_json, open_access_json,"
        " best_oa_location_json, referenced_works_json,"
        " data_provenance, created_at, updated_at)"
        " VALUES (?, ?, ?, NULL, 0, 'article', '[]', NULL, NULL, NULL, '[]', ?, ?, ?)",
        (f"https://dryalex.local/works/{digest}", norm, f"Citing Work: {norm}",
         provenance or "coci", now, now),
    )
    conn.execute("DELETE FROM titles_fts WHERE work_id = ?",
                 (f"https://dryalex.local/works/{digest}",))
    conn.execute("INSERT INTO titles_fts (title, work_id) VALUES (?, ?)",
                 (f"Citing Work: {norm}", f"https://dryalex.local/works/{digest}"))
    conn.commit()
    row = conn.execute("SELECT * FROM works WHERE lower(doi) = ?", (norm,)).fetchone()
    return _row_to_record(row) if row else None


def get_referenced_ids(record: Dict[str, Any]) -> List[str]:
    """Parse the stored referenced_works id list (tolerates JSON or list)."""
    raw = record.get("referenced_works_json", record.get("referenced_works"))
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(i) for i in raw if i]
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(parsed, list):
        return [str(i) for i in parsed if i]
    return []


def count_works(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM works").fetchone()
    return int(row["n"])


# ------------------------------------------------------------- serialization

def _parse_json_field(record: Dict[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        if name in record and record[name] is not None:
            val = record[name]
            if isinstance(val, str):
                try:
                    return json.loads(val)
                except json.JSONDecodeError:
                    return val
            return val
    return default


def record_to_openalex(record: Dict[str, Any]) -> Dict[str, Any]:
    """Serialize a works row to the OpenAlex works schema subset.

    Guaranteed keys (Zero Client Modification): ``id, doi, title,
    publication_year, cited_by_count, authorships, primary_location,
    open_access, best_oa_location, type`` — plus honest ``data_provenance``.
    Related/derived keys (``referenced_works``) included when stored.
    """
    doi = record.get("doi")
    return {
        "id": record.get("id"),
        "doi": f"https://doi.org/{doi}" if doi else None,
        "title": record.get("title"),
        "publication_year": record.get("publication_year"),
        "cited_by_count": record.get("cited_by_count", 0) or 0,
        "authorships": _parse_json_field(record, "authorships", "authorships_json", default=[]),
        "primary_location": _parse_json_field(
            record, "primary_location", "primary_location_json", default={}),
        "open_access": _parse_json_field(
            record, "open_access", "open_access_json", default={}),
        "best_oa_location": _parse_json_field(
            record, "best_oa_location", "best_oa_location_json", default=None),
        "type": record.get("type", "article") or "article",
        "referenced_works": _parse_json_field(
            record, "referenced_works", "referenced_works_json", default=[]),
        "data_provenance": record.get("data_provenance"),
    }
