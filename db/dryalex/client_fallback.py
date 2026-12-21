"""DryAlex transparent live fallback — Crossref → OpenAlex schema.

Policy (``dryalex_spec.json`` §fallback_policy):

- Trigger: record not found in the local works table.
- Action: query ``api.crossref.org/works/{doi}``, convert to the OpenAlex
  works subset schema, tag ``data_provenance = "crossref_live_fallback"``,
  and cache the converted record in the local works table.
- Honesty: the provenance tag is never hidden; callers (and the Stage 0
  gate) can always tell a fallback record from a locally indexed one.
- No fabrication: transport/parse failures return ``None`` — never a
  synthesized record.

Ponytail: stdlib only (urllib). Honors ``DRYLAB_EGRESS_PROXY`` when set.
"""

from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

try:
    from .store.db import clean_doi, get_connection, get_work_by_doi, upsert_work
    from .indexer.ingest_ledger import mint_dryalex_id
except ImportError:  # direct / top-level execution (python3 indexer/ingest_ledger.py style)
    from store.db import clean_doi, get_connection, get_work_by_doi, upsert_work
    from indexer.ingest_ledger import mint_dryalex_id

__all__ = [
    "FALLBACK_PROVENANCE",
    "CROSSREF_BASE",
    "CrossrefUnavailable",
    "crossref_to_openalex",
    "fetch_crossref",
    "resolve_doi",
]

FALLBACK_PROVENANCE = "crossref_live_fallback"
CROSSREF_BASE = "https://api.crossref.org"
USER_AGENT = "DryLab-DryAlex/0.1"


class CrossrefUnavailable(RuntimeError):
    """Crossref transport failure — distinct from 'record absent'."""


def _opener(proxy: Optional[str], timeout_s: int):
    handlers: List[Any] = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers), timeout_s


def fetch_crossref(
    doi: str,
    *,
    timeout_s: int = 20,
    proxy: Optional[str] = None,
    mailto: str = "",
) -> Dict[str, Any]:
    """Fetch the raw Crossref ``message`` for ``doi`` (raises on failure)."""
    norm = clean_doi(doi)
    if not norm:
        raise ValueError(f"invalid DOI: {doi!r}")
    proxy = proxy if proxy is not None else (os.environ.get("DRYLAB_EGRESS_PROXY") or None)
    url = f"{CROSSREF_BASE}/works/{urllib.parse.quote(norm, safe='')}"
    if mailto:
        url += f"?mailto={urllib.parse.quote(mailto)}"
    opener, timeout = _opener(proxy, timeout_s)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise CrossrefUnavailable(f"Crossref 404 for {norm}") from exc
        raise CrossrefUnavailable(f"Crossref HTTP {exc.code} for {norm}") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise CrossrefUnavailable(f"Crossref transport failure: {exc}") from exc
    message = (payload or {}).get("message") or {}
    if not message:
        raise CrossrefUnavailable(f"Crossref empty message for {norm}")
    return message


def _crossref_year(msg: Dict[str, Any]) -> Optional[int]:
    for key in ("published", "published-print", "published-online", "created"):
        block = msg.get(key) or {}
        parts = (block.get("date-parts") or [[]])[0]
        if parts and isinstance(parts[0], int) and 1500 <= parts[0] <= 2100:
            return parts[0]
    return None


def _crossref_authorships(msg: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    authors = msg.get("author") or []
    for i, author in enumerate(authors):
        if not isinstance(author, dict):
            continue
        name = " ".join(p for p in (author.get("given"), author.get("family")) if p).strip()
        if not name:
            name = str(author.get("name") or author.get("literal") or "").strip()
        if name:
            out.append({"author": {"display_name": name},
                        "author_position": "first" if i == 0 else "middle"})
    return out


_TYPE_MAP = {
    "journal-article": "article",
    "proceedings-article": "article",
    "posted-content": "preprint",
    "book-chapter": "chapter",
    "book": "book",
    "dataset": "dataset",
    "component": "article",
}


def crossref_to_openalex(message: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a Crossref work ``message`` to the OpenAlex works subset schema."""
    doi = clean_doi(message.get("DOI"))
    if not doi:
        raise ValueError("Crossref message carries no DOI")
    title = ""
    raw_title = message.get("title") or []
    if isinstance(raw_title, list) and raw_title:
        title = str(raw_title[0]).strip()
    elif isinstance(raw_title, str):
        title = raw_title.strip()
    if not title:
        raise ValueError(f"Crossref message for {doi} carries no title")
    container = message.get("container-title") or []
    venue = str(container[0]).strip() if container else ""
    landing = str(message.get("URL") or f"https://doi.org/{doi}").strip()
    pdf_url: Optional[str] = None
    for link in message.get("link") or []:
        if isinstance(link, dict) and "pdf" in str(link.get("content-type", "")).lower():
            pdf_url = str(link.get("URL") or "").strip() or None
            break
    is_oa = bool(pdf_url)
    try:
        cited = max(0, int(message.get("is-referenced-by-count") or 0))
    except (TypeError, ValueError):
        cited = 0
    raw_type = str(message.get("type") or "").strip()
    return {
        "id": mint_dryalex_id(doi),
        "doi": doi,
        "title": title,
        "publication_year": _crossref_year(message),
        "cited_by_count": cited,
        "type": _TYPE_MAP.get(raw_type, "article"),
        "authorships": _crossref_authorships(message),
        "primary_location": {
            "landing_page_url": landing,
            "pdf_url": pdf_url,
            "source": {"display_name": venue or None},
            "is_oa": is_oa,
        },
        "open_access": {"is_oa": is_oa,
                        "oa_status": "gold" if is_oa else "closed"},
        "best_oa_location": ({"landing_page_url": landing, "pdf_url": pdf_url}
                             if pdf_url else None),
        "referenced_works": [],
        "data_provenance": FALLBACK_PROVENANCE,
    }


def resolve_doi(
    doi: str,
    conn: Optional[sqlite3.Connection] = None,
    *,
    db_path: Any = None,
    cache: bool = True,
    timeout_s: int = 20,
) -> Optional[Dict[str, Any]]:
    """Local-first DOI resolution with transparent Crossref fallback.

    Returns the stored works *row* (not the serialized schema). ``None``
    means absent locally and unresolvable upstream — never fabricated.
    """
    norm = clean_doi(doi)
    if not norm:
        return None
    own_conn = False
    if conn is None:
        conn = get_connection(db_path)
        own_conn = True
    try:
        local = get_work_by_doi(conn, norm)
        if local:
            return local
        try:
            message = fetch_crossref(norm, timeout_s=timeout_s)
            converted = crossref_to_openalex(message)
        except (CrossrefUnavailable, ValueError):
            return None
        if not cache:
            return None
        return upsert_work(conn, converted)
    finally:
        if own_conn:
            conn.close()
