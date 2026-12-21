"""shared-services/libs/drylab_reference_registry.py — 축적형 서지 원장.

분석에 쓰인 근거 문헌을 한 곳에 모은다. 정본은 SQLite 한 파일이고, 나머지는 파생물이다:

    reference-library/registry.sqlite   references + usages (정본)
    reference-library/library/<slug>.json  레코드 1건 = 파일 1개 (뉴럴링크 워처가 색인)
    papers/researchrabbit/master.ris    원장 전체에서 재생성 (멱등)

설계 원칙:
  * 식별자는 DOI 정규화 값. DOI가 없으면 `title:<정규화 제목>`. 그래서 같은 논문을
    여러 번 분석해도 행은 하나이고 `uses`만 늘어난다.
  * 후보와 검증을 `status`로 분리한다. OpenAlex/RR에서 들어온 항목은 `unverified`이며,
    게이트가 레지스트리에서 확인한 항목만 `verified`가 된다 (lit_discovery 불변식과 동일).
  * 근거 텍스트는 여기에 저장하지 않는다. `evidence_sha256`만 남기고 본문은
    `evidence/citation-evidence/` 캐시에 둔다 — 원장이 비대해지지 않게.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

_LIBS_DIR = Path(__file__).resolve().parent
if str(_LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(_LIBS_DIR))

from drylab_db_guard import SchemaDriftError, connect_guarded, load_schema_sql  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO_ROOT / "knowledge" / "reference-library"
DEFAULT_MASTER_RIS = REPO_ROOT / "papers" / "researchrabbit" / "reflib-master.ris"

_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)
# Registrant width is deliberately loose (1-9 digits), matching
# drylab_rr_zotero_bridge._DOI_VALUE_RE: this is value cleanup, not identity authority,
# and narrowing it would silently drop internal 10.1/x identifiers.
_DOI_RE = re.compile(r"10\.\d{1,9}/\S+", re.I)
_TITLE_NOISE_RE = re.compile(r"[^0-9a-z가-힣]+")


def normalize_doi(raw: Optional[str]) -> Optional[str]:
    """Canonical DOI: bare, lowercase, trailing punctuation removed."""
    if not raw:
        return None
    value = _DOI_PREFIX_RE.sub("", str(raw).strip())
    match = _DOI_RE.search(value)
    if not match:
        return None
    return match.group(0).rstrip(".,;:)]}").lower()


def normalize_title(title: Optional[str]) -> str:
    return _TITLE_NOISE_RE.sub("", (title or "").lower())


def reference_key(doi: Optional[str], title: Optional[str]) -> Optional[str]:
    """DOI first; a normalised title is the fallback identity (never the raw title)."""
    normalized = normalize_doi(doi)
    if normalized:
        return normalized
    slug = normalize_title(title)
    return f"title:{slug}" if slug else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(key: str) -> str:
    safe = re.sub(r"[^0-9a-z]+", "-", key.lower()).strip("-")[:60]
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"{safe or 'ref'}-{digest}"


def classify_manuscript_scope(manuscript_path: str | Path) -> str:
    """Classify a manuscript path as ``'repo'`` or ``'external'`` (``'unclassified'`` if empty)."""
    raw = str(manuscript_path).strip()
    if not raw:
        return "unclassified"
    p = Path(raw)
    if p.is_absolute():
        try:
            p.resolve().relative_to(REPO_ROOT.resolve())
            return "repo"
        except ValueError:
            return "external"
    if raw.startswith("..") or (p.parts and p.parts[0] == ".."):
        return "external"
    try:
        (REPO_ROOT / p).resolve().relative_to(REPO_ROOT.resolve())
        return "repo"
    except ValueError:
        return "external"


SCHEMA = load_schema_sql("reference")


@dataclass(frozen=True)
class UpsertResult:
    ref_key: str
    created: bool
    record: Dict[str, Any]


class ReferenceRegistry:
    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = Path(root or DEFAULT_ROOT)
        self.library_dir = self.root / "library"
        self.db_path = self.root / "registry.sqlite"
        self.root.mkdir(parents=True, exist_ok=True)
        self.library_dir.mkdir(parents=True, exist_ok=True)
        with closing(self._connect(init_if_empty=True)) as conn, conn:
            conn.executescript(SCHEMA)
            # Migration for registries created before title_norm existed.
            columns = [row[1] for row in conn.execute("PRAGMA table_info(ref_records)")]
            if "title_norm" not in columns:
                conn.execute("ALTER TABLE ref_records ADD COLUMN title_norm TEXT")
            if "abstract" not in columns:
                conn.execute("ALTER TABLE ref_records ADD COLUMN abstract TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_references_title_norm ON ref_records(title_norm)"
            )
            pending = conn.execute(
                "SELECT ref_key, title FROM ref_records WHERE title_norm IS NULL AND title IS NOT NULL"
            ).fetchall()
            for ref_key, title in pending:
                conn.execute(
                    "UPDATE ref_records SET title_norm = ? WHERE ref_key = ?",
                    (normalize_title(title), ref_key),
                )

    def _connect(self, *, init_if_empty: bool = False) -> sqlite3.Connection:
        return connect_guarded(
            self.db_path,
            "reference",
            row_factory=sqlite3.Row,
            wal=False,
            foreign_keys=False,
            init_if_empty=init_if_empty,
        )

    # ------------------------------------------------------------------ writes

    def upsert(self, entry: Dict[str, Any]) -> Optional[UpsertResult]:
        """Records one reference. Returns None when the entry has no usable identity."""
        key = reference_key(entry.get("doi"), entry.get("title"))
        if not key:
            return None
        now = _now()
        doi = normalize_doi(entry.get("doi"))
        title_norm = normalize_title(entry.get("title"))
        if not doi and title_norm:
            # A paper without a DOI in this source may already exist under a DOI key.
            # Merging on the normalised title keeps one row per work.
            with closing(self._connect()) as conn:
                match = conn.execute(
                    "SELECT ref_key FROM ref_records WHERE title_norm = ? LIMIT 1", (title_norm,)
                ).fetchone()
            if match:
                key = match[0]
        authors = entry.get("authors") or []
        if isinstance(authors, str):
            authors = [authors]
        verdict = entry.get("verdict")
        evidence_sha = entry.get("evidence_sha256")
        source = entry.get("evidence_source")
        abstract = entry.get("abstract")
        status = "verified" if entry.get("verified", True) else "unverified"
        if entry.get("status") in ("verified", "unverified", "pushed", "failed"):
            status = entry["status"]

        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM ref_records WHERE ref_key = ?", (key,)).fetchone()
            created = row is None
            if created:
                conn.execute(
                    """INSERT INTO ref_records
                       (ref_key, doi, title, authors_json, year, journal, zotero_key,
                        first_seen_utc, last_used_utc, uses, evidence_source,
                        evidence_sha256, verdict_last, status, title_norm, abstract)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (key, doi, entry.get("title"), json.dumps(authors, ensure_ascii=False),
                     entry.get("year"), entry.get("journal"), entry.get("zotero_key"),
                     now, now, 1, source, evidence_sha, verdict, status, title_norm, abstract),
                )
            else:
                # Never let a later thin record erase a richer earlier one.
                conn.execute(
                    """UPDATE ref_records SET
                         last_used_utc = ?, uses = uses + 1,
                         doi = COALESCE(?, doi), title = COALESCE(?, title),
                         authors_json = CASE WHEN ? != '[]' THEN ? ELSE authors_json END,
                         year = COALESCE(?, year), journal = COALESCE(?, journal),
                         evidence_source = COALESCE(?, evidence_source),
                         evidence_sha256 = COALESCE(?, evidence_sha256),
                         verdict_last = COALESCE(?, verdict_last),
                         status = CASE WHEN ? = 'verified' THEN 'verified' ELSE status END,
                         zotero_key = COALESCE(?, zotero_key),
                         title_norm = COALESCE(?, title_norm),
                         abstract = COALESCE(?, abstract)
                       WHERE ref_key = ?""",
                    (now, doi, entry.get("title"),
                     json.dumps(authors, ensure_ascii=False), json.dumps(authors, ensure_ascii=False),
                     entry.get("year"), entry.get("journal"), source, evidence_sha,
                     verdict, status, entry.get("zotero_key"), title_norm or None, abstract, key),
                )
            record = dict(conn.execute("SELECT * FROM ref_records WHERE ref_key = ?", (key,)).fetchone())
            conn.commit()

        self._mirror(record)
        return UpsertResult(ref_key=key, created=created, record=record)

    def record_usage(
        self,
        ref_key: str,
        manuscript_path: str,
        verdict: str,
        manuscript_scope: Optional[str] = None,
    ) -> None:
        scope = (
            manuscript_scope
            if manuscript_scope is not None
            else classify_manuscript_scope(manuscript_path)
        )
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """INSERT INTO usages (ref_key, manuscript_path, manuscript_scope, verdict, checked_utc)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(ref_key, manuscript_path)
                   DO UPDATE SET checked_utc = excluded.checked_utc,
                                 manuscript_scope = excluded.manuscript_scope,
                                 verdict = excluded.verdict""",
                (ref_key, str(manuscript_path), scope, verdict, _now()),
            )
            conn.commit()
        # Keep the neural-link mirror in step with its usage history.
        row = self.get(ref_key)
        if row:
            self._mirror(row)

    def set_status(self, ref_key: str, status: str, note: str = "") -> None:
        """Demotes/promotes a record. Used when an evidence check contradicts a prior status."""
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE ref_records SET status = ? WHERE ref_key = ?", (status, ref_key)
            )
            conn.commit()
        row = self.get(ref_key)
        if row:
            self._mirror(row)

    def mark_zotero(self, ref_key: str, zotero_key: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE ref_records SET zotero_key = ?, status = 'pushed' WHERE ref_key = ?",
                (zotero_key, ref_key),
            )
            conn.commit()
        row = self.get(ref_key)
        if row:
            self._mirror(row)

    # ------------------------------------------------------------------- reads

    def get(self, ref_key: str) -> Optional[Dict[str, Any]]:
        with closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM ref_records WHERE ref_key = ?", (ref_key,)).fetchone()
        return dict(row) if row else None

    def get_by_title_norm(self, title_norm: str) -> Optional[Dict[str, Any]]:
        if not title_norm:
            return None
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM ref_records WHERE title_norm = ? LIMIT 1", (title_norm,)
            ).fetchone()
        return dict(row) if row else None

    def iter_records(self, *, status: Optional[str] = None) -> Iterable[Dict[str, Any]]:
        query = "SELECT * FROM ref_records"
        params: List[Any] = []
        if status:
            query += " WHERE status = ?"
            params.append(status)
        query += " ORDER BY last_used_utc DESC"
        with closing(self._connect()) as conn, conn:
            for row in conn.execute(query, params):
                yield dict(row)

    def find(self, query: str, limit: int = 20) -> List[Dict[str, Any]]:
        needle = f"%{query.lower()}%"
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                """SELECT * FROM ref_records
                   WHERE lower(title) LIKE ? OR lower(doi) LIKE ? OR ref_key LIKE ?
                   ORDER BY uses DESC, last_used_utc DESC LIMIT ?""",
                (needle, needle, needle, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def usages_for(self, ref_key: str) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM usages WHERE ref_key = ? ORDER BY checked_utc DESC", (ref_key,)
            ).fetchall()
        out = [dict(r) for r in rows]
        for row in out:
            if row.get("manuscript_scope") == "unclassified":
                raise SchemaDriftError(
                    f"unclassified manuscript_scope in usages for {ref_key}: {row.get('manuscript_path')}"
                )
        return out

    def merge_duplicates(self) -> List[Dict[str, Any]]:
        """Collapses rows that share a normalised title into the richest key.

        Preference: has a Zotero key > has a DOI > verified > most used. Usage rows are
        repointed, `uses` summed, and the losing mirror file deleted.
        """
        merged: List[Dict[str, Any]] = []
        with closing(self._connect()) as conn, conn:
            groups = conn.execute(
                """SELECT title_norm FROM ref_records
                   WHERE title_norm IS NOT NULL AND title_norm != ''
                   GROUP BY title_norm HAVING COUNT(*) > 1"""
            ).fetchall()
        for group in groups:
            norm = group[0]
            with closing(self._connect()) as conn, conn:
                rows = [dict(r) for r in conn.execute(
                    "SELECT * FROM ref_records WHERE title_norm = ?", (norm,))]
            if len(rows) < 2:
                continue
            rows.sort(key=lambda r: (bool(r.get("zotero_key")), bool(r.get("doi")),
                                     r.get("status") == "verified", r.get("uses") or 0), reverse=True)
            keeper, losers = rows[0], rows[1:]
            total_uses = sum((r.get("uses") or 0) for r in rows)
            with closing(self._connect()) as conn, conn:
                conn.execute("UPDATE ref_records SET uses = ? WHERE ref_key = ?",
                             (total_uses, keeper["ref_key"]))
                for loser in losers:
                    conn.execute(
                        """INSERT OR IGNORE INTO usages (ref_key, manuscript_path, manuscript_scope, verdict, checked_utc)
                           SELECT ?, manuscript_path, manuscript_scope, verdict, checked_utc FROM usages WHERE ref_key = ?""",
                        (keeper["ref_key"], loser["ref_key"]),
                    )
                    conn.execute("DELETE FROM usages WHERE ref_key = ?", (loser["ref_key"],))
                    conn.execute("DELETE FROM ref_records WHERE ref_key = ?", (loser["ref_key"],))
                conn.commit()
            for loser in losers:
                stale = self.library_dir / f"{_slug(loser['ref_key'])}.json"
                if stale.exists():
                    stale.unlink()
            record = self.get(keeper["ref_key"])
            if record:
                self._mirror(record)
            merged.append({"kept": keeper["ref_key"], "absorbed": [r["ref_key"] for r in losers]})
        return merged

    def stats(self) -> Dict[str, Any]:
        with closing(self._connect()) as conn, conn:
            total = conn.execute("SELECT COUNT(*) FROM ref_records").fetchone()[0]
            by_status = {
                row["status"]: row["n"]
                for row in conn.execute("SELECT status, COUNT(*) AS n FROM ref_records GROUP BY status")
            }
            by_source = {
                row["evidence_source"] or "unresolved": row["n"]
                for row in conn.execute(
                    "SELECT evidence_source, COUNT(*) AS n FROM ref_records GROUP BY evidence_source"
                )
            }
            with_doi = conn.execute("SELECT COUNT(*) FROM ref_records WHERE doi IS NOT NULL").fetchone()[0]
            pushed = conn.execute(
                "SELECT COUNT(*) FROM ref_records WHERE zotero_key IS NOT NULL"
            ).fetchone()[0]
            uses = conn.execute("SELECT COALESCE(SUM(uses), 0) FROM ref_records").fetchone()[0]
            last = conn.execute("SELECT MAX(last_used_utc) FROM ref_records").fetchone()[0]
            usage_rows = conn.execute("SELECT COUNT(*) FROM usages").fetchone()[0]
        return {
            "total": total,
            "with_doi": with_doi,
            "pushed_to_zotero": pushed,
            "total_uses": uses,
            "usage_rows": usage_rows,
            "by_status": by_status,
            "by_evidence_source": by_source,
            "last_used_utc": last,
        }

    # ------------------------------------------------------------- derivatives

    def _mirror(self, record: Dict[str, Any]) -> None:
        """One JSON file per reference so the neural watcher indexes it as a node."""
        payload = dict(record)
        try:
            payload["authors"] = json.loads(record.get("authors_json") or "[]")
        except json.JSONDecodeError:
            payload["authors"] = []
        payload["usages"] = self.usages_for(record["ref_key"])[:20]
        path = self.library_dir / f"{_slug(record['ref_key'])}.json"
        try:
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def rebuild_mirrors(self) -> int:
        count = 0
        for record in self.iter_records():
            self._mirror(record)
            count += 1
        return count

    def export_ris(self, out_path: Optional[Path] = None) -> Path:
        """Rewrites master.ris from the whole registry (idempotent: same input, same bytes)."""
        from drylab_reference_library import export_ris

        records = []
        for record in self.iter_records():
            try:
                authors = json.loads(record.get("authors_json") or "[]")
            except json.JSONDecodeError:
                authors = []
            records.append({
                "title": record.get("title"),
                "authors": authors,
                "year": record.get("year"),
                "journal": record.get("journal"),
                "doi": record.get("doi"),
                "status": record.get("status"),
            })
        target = Path(out_path or DEFAULT_MASTER_RIS)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(export_ris(records), encoding="utf-8")
        return target


def harvest_reference(
    registry: ReferenceRegistry,
    *,
    ref: Any,
    manuscript_path: str,
    verdict: Optional[str],
    evidence_source: Optional[str] = None,
    evidence_text: Optional[str] = None,
) -> Optional[UpsertResult]:
    """Glue for analysis runs: one cited work + its verdict -> registry row."""
    doi = getattr(ref, "doi", None)
    title = getattr(ref, "title", None)
    if not title:
        raw = (getattr(ref, "raw", "") or "").strip()
        title = raw[:200] or None
    lead = getattr(ref, "lead_author", None)
    result = registry.upsert({
        "doi": doi,
        "title": title,
        "authors": [lead] if lead else [],
        "evidence_source": evidence_source,
        "evidence_sha256": (
            hashlib.sha256(evidence_text.encode("utf-8")).hexdigest() if evidence_text else None
        ),
        "verdict": verdict,
        "verified": bool(evidence_text),
    })
    if result is not None:
        registry.record_usage(result.ref_key, manuscript_path, verdict or "UNVERIFIED")
    return result


def reconstruct_abstract(inverted_index: Optional[Dict[str, List[int]]]) -> Optional[str]:
    """OpenAlex stores abstracts as {token: [positions]}; rebuild the sentence order."""
    if not inverted_index:
        return None
    slots: Dict[int, str] = {}
    for token, positions in inverted_index.items():
        for position in positions or []:
            if isinstance(position, int):
                slots[position] = token
    if not slots:
        return None
    text = " ".join(slots[i] for i in sorted(slots))
    return text.strip() or None


def openalex_candidate(work: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Maps an OpenAlex work onto a registry entry. Returns None when it has no identity."""
    doi = work.get("doi") or ""
    doi = doi.replace("https://doi.org/", "") if isinstance(doi, str) else ""
    title = work.get("title") or work.get("display_name")
    if not doi and not title:
        return None
    authors = [
        (a.get("author") or {}).get("display_name", "")
        for a in (work.get("authorships") or [])
    ]
    source = ((work.get("primary_location") or {}).get("source") or {}).get("display_name")
    abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
    entry: Dict[str, Any] = {
        "doi": doi or None,
        "title": title,
        "authors": [a for a in authors if a],
        "year": str(work.get("publication_year") or "")[:4] or None,
        "journal": source,
        # Candidates are unverified until an evidence check promotes them; an OpenAlex
        # abstract is evidence, so those arrive verified with its hash.
        "status": "verified" if abstract else "unverified",
        "verified": bool(abstract),
        "evidence_source": "openalex" if abstract else None,
        "evidence_sha256": (
            hashlib.sha256(abstract.encode("utf-8")).hexdigest() if abstract else None
        ),
        "abstract": abstract,
        "openalex_id": work.get("id"),
        "cited_by_count": work.get("cited_by_count"),
    }
    return entry
