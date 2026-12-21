"""AI DryLab Zotero Synchronization Client & Ledger Anchoring (drylab_zotero_sync.py).

Synchronizes verified scholarly literature directly into the researcher's Zotero personal library:
  1. Secure Credential Resolution:
     - Priority 1: Environment variables (ZOTERO_API_KEY, ZOTERO_USER_ID)
     - Priority 2: control/.zotero_credentials.json (gitignored secret file)
  2. Duplicate Prevention & Resolution:
     - Queries Zotero library by DOI or Title to check for existing entries.
     - Updates existing records with DryLab verification tags rather than creating duplicates.
  3. Rich Metadata & Provenance Attachment:
     - Sets collections (e.g. 02_Cultured_Meat_Engineering, 01_Immortalization_Systems, etc.)
     - Attaches Open Access PDF link as a linked child attachment item.
     - Creates structured audit note detailing verification status, source registry, and PDF SHA-256.
  4. Evidence Ledger Integration:
     - Anchors synchronization events to evidence/EXP-ZOTERO-SYNC-*.json.

Ponytail Directive:
  - Pure standard library (urllib.request, json, os, pathlib, hashlib).
  - Deterministic mock mode for offline testing and air-gapped CI.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LIBS_DIR = PROJECT_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_zotero_normalizer import (
    KNOWN_COLLECTIONS,
    drylab_to_zotero_item,
    map_domain_to_collection,
    zotero_to_drylab_record,
)
from drylab_lit_discovery import parse_archive_identifier

CREDENTIALS_FILE = PROJECT_ROOT / "control" / ".zotero_credentials.json"
ZOTERO_API_BASE = "https://api.zotero.org"


class ZoteroUnavailable(RuntimeError):
    """Zotero REST 전송 실패(무응답·타임아웃·차단).

    # ponytail: 기존 메서드들은 예외를 삼키고 빈 리스트를 돌려주는데, 그러면 '장애'와
    # '컬렉션이 비어 있음'이 구분되지 않아 "가져올 문헌이 없다"로 오기된다. 역방향
    # 읽기(ResearchRabbit 인입 경로)는 그 오기가 곧 '탐색 결과 누락'이므로 구분한다.
    """


class ZoteroSyncClient:
    """Zotero Web API client for AI DryLab Sovereign Pipeline."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        user_id: Optional[Union[str, int]] = None,
        *,
        timeout_s: int = 15,
        user_agent: str = "DryLab-ZoteroSync/1.0",
        proxy: Optional[str] = None,
    ) -> None:
        self.api_key, self.user_id = self._resolve_credentials(api_key, user_id)
        self.timeout_s = timeout_s
        self.user_agent = user_agent
        # 거버넌스 egress 프록시(선택). None 이면 직접 송신 — 기존 동기화 경로의
        # 동작은 그대로다. 역방향 읽기(RR 회수)만 이 채널을 태운다.
        self.proxy = proxy if proxy is not None else (os.environ.get("DRYLAB_EGRESS_PROXY") or None)

    def _resolve_credentials(
        self,
        api_key: Optional[str],
        user_id: Optional[Union[str, int]],
    ) -> Tuple[Optional[str], Optional[str]]:
        """Resolves API key and user ID from arguments, environment, or secret file."""
        key = api_key or os.environ.get("ZOTERO_API_KEY")
        uid = str(user_id) if user_id else os.environ.get("ZOTERO_USER_ID")

        if not key or not uid:
            if CREDENTIALS_FILE.exists():
                try:
                    creds = json.loads(CREDENTIALS_FILE.read_text(encoding="utf-8"))
                    key = key or creds.get("api_key")
                    uid = uid or str(creds.get("user_id"))
                except Exception:
                    pass

        return key, uid

    def is_configured(self) -> bool:
        """Returns True if API key and user ID are present."""
        return bool(self.api_key and self.user_id)

    def _headers(self) -> Dict[str, str]:
        headers = {
            "User-Agent": self.user_agent,
            "Zotero-API-Version": "3",
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["Zotero-API-Key"] = self.api_key
        return headers

    def get_collections(self, mock: bool = False) -> List[Dict[str, Any]]:
        """Retrieves user collections list."""
        if mock:
            return [{"key": k, "data": {"name": name}} for name, k in KNOWN_COLLECTIONS.items()]

        if not self.is_configured():
            return []

        url = f"{ZOTERO_API_BASE}/users/{self.user_id}/collections"
        req = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return []

    def get_or_create_collection(self, name: str, parent_key: Optional[str] = None) -> Optional[str]:
        """Gets existing collection by name or creates it in Zotero, returning its key."""
        if not self.is_configured():
            return None
        cols = self.get_collections()
        for col in cols:
            cdata = col.get("data", {})
            if cdata.get("name") == name:
                return col.get("key")
        # Create collection
        url = f"{ZOTERO_API_BASE}/users/{self.user_id}/collections"
        payload = [{"name": name}]
        if parent_key:
            payload[0]["parentCollection"] = parent_key
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                successes = data.get("success", {})
                if successes:
                    return list(successes.values())[0]
        except Exception:
            return None
        return None

    def add_items_to_collection(self, collection_key: str, item_keys: List[str]) -> bool:
        """Adds multiple items to a Zotero collection."""
        if not self.is_configured() or not collection_key or not item_keys:
            return False
        url = f"{ZOTERO_API_BASE}/users/{self.user_id}/collections/{collection_key}/items"
        # Space-separated keys in request body
        body = " ".join(k.strip() for k in item_keys if k and k.strip()).encode("utf-8")
        headers = {**self._headers(), "Content-Type": "text/plain"}
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s):
                return True
        except Exception:
            return False

    def find_item_by_doi(self, doi: str, mock: bool = False) -> Optional[Dict[str, Any]]:
        """Searches Zotero library for an existing item with matching DOI."""
        if not doi:
            return None
        if mock:
            return None  # In mock mode, simulate fresh item unless specified

        if not self.is_configured():
            return None

        params = urllib.parse.urlencode({"q": doi.strip()})
        url = f"{ZOTERO_API_BASE}/users/{self.user_id}/items?{params}"
        req = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                items = json.loads(resp.read().decode("utf-8", errors="replace"))
                for it in items:
                    it_doi = it.get("data", {}).get("DOI", "").strip().lower()
                    if it_doi == doi.strip().lower():
                        return it
        except Exception:
            return None
        return None

    # ------------------------------------------------------------------
    # 역방향 읽기 — ResearchRabbit 등 UI 탐색 도구가 Zotero 에 넣은 항목 회수
    #
    # # ponytail: RR 에는 공개 API 가 없고 RR→Zotero 는 공식적으로 BibTeX export
    # 경로다(2026-09-21 공식 헬프 확인). 즉 **Zotero 가 교환 버스** 역할을 한다.
    # 여기서 읽어온 항목은 '후보'일 뿐이며, 원장 인입은 반드시 팩트체크 게이트를 거친다.
    # ------------------------------------------------------------------
    def _get_json(self, url: str) -> Any:
        """Zotero REST GET (전송 실패는 ZoteroUnavailable). 테스트에서 오버라이드 지점.

        proxy 가 설정되어 있으면 거버넌스 egress 프록시를 경유한다 — 발견 경로가
        임의 외부 호스트로 새지 않게 화이트리스트를 적용받기 위함이다.
        """
        handlers: List[Any] = []
        if self.proxy:
            handlers.append(
                urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})
            )
        opener = urllib.request.build_opener(*handlers)
        req = urllib.request.Request(url, headers=self._headers())
        try:
            with opener.open(req, timeout=self.timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise ZoteroUnavailable(f"{url} → {type(exc).__name__}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ZoteroUnavailable(f"Zotero 응답 해석 실패: {exc}") from exc

    def list_collection_items(
        self,
        collection_key: str,
        *,
        max_items: int = 100,
        mock: bool = False,
    ) -> List[Dict[str, Any]]:
        """컬렉션 항목을 읽어온다 (top-level 서지 항목만).

        반환: Zotero item dict 목록. 전송 실패 시 ZoteroUnavailable — 빈 리스트로
        침묵하지 않는다.
        """
        if not collection_key:
            return []
        if mock:
            return []
        if not self.is_configured():
            raise ZoteroUnavailable("Zotero 자격증명 미설정 (ZOTERO_API_KEY / ZOTERO_USER_ID)")

        items: List[Dict[str, Any]] = []
        start = 0
        page = min(100, max_items)
        while len(items) < max_items:
            url = (
                f"{ZOTERO_API_BASE}/users/{self.user_id}/collections/"
                f"{urllib.parse.quote(collection_key)}/items"
                f"?limit={page}&start={start}&format=json"
            )
            batch = self._get_json(url)
            if not isinstance(batch, list) or not batch:
                break
            items.extend(batch)
            if len(batch) < page:
                break
            start += len(batch)
        return items[:max_items]

    def read_discovery_candidates(
        self,
        collection_key: str,
        *,
        max_items: int = 100,
        mock: bool = False,
        relation: str = "collection_member",
    ) -> List[Dict[str, Any]]:
        """컬렉션 항목을 발견 후보 dict 로 변환한다 (첨부·노트 제외).

        반환 dict 키는 drylab_lit_discovery.DiscoveryCandidate 와 동일하게 맞춰
        라이브러리 간 결합 없이 전달 가능하게 했다(순환 import 회피).
        """
        out: List[Dict[str, Any]] = []
        for item in self.list_collection_items(collection_key, max_items=max_items, mock=mock):
            data = (item or {}).get("data") or {}
            if data.get("itemType") in ("attachment", "note"):
                continue
            year = None
            date = str(data.get("date") or "")
            if date[:4].isdigit():
                year = int(date[:4])
            # archiveID 는 범용 필드다. 접두사로 종류를 판정하고, 판정 불가한 값은
            # 버리지 않고 provenance_note 에 남긴다(무엇이 있었는지 감사 가능하게).
            archive_raw = (data.get("archiveID") or "").strip()
            ident = parse_archive_identifier(archive_raw)
            notes = [f"zotero collection={collection_key} key={data.get('key')}"]
            if archive_raw and not (ident["arxiv_id"] or ident["pmid"]):
                notes.append(f"archiveID 미판정={archive_raw!r}")
            out.append({
                "title": (data.get("title") or "").strip(),
                "doi": (data.get("DOI") or "").strip() or None,
                "arxiv_id": ident["arxiv_id"],
                "pmid": ident["pmid"],
                "year": year,
                "authors": [
                    f"{c.get('lastName', '')}, {c.get('firstName', '')}".strip(", ")
                    for c in (data.get("creators") or [])
                ],
                "venue": (data.get("publicationTitle") or "").strip(),
                "discovery_source": "zotero_collection",
                "relation": relation,
                "provenance_url": (item or {}).get("links", {}).get("self", {}).get("href"),
                "provenance_note": " · ".join(notes),
            })
        return out

    def sync_verified_paper(
        self,
        paper_data: Dict[str, Any],
        *,
        collection_key: Optional[str] = None,
        extra_tags: Optional[List[str]] = None,
        attach_pdf: bool = True,
        attach_audit_note: bool = True,
        mock: bool = False,
    ) -> Dict[str, Any]:
        """Uploads or updates a verified paper in Zotero, attaching PDF and audit note."""
        doi = paper_data.get("doi")
        title = paper_data.get("canonical_title") or paper_data.get("title") or "Untitled"

        # Check existing item to prevent duplicate entries
        existing_item = self.find_item_by_doi(doi, mock=mock) if doi else None

        # Format payload using OMP normalizer
        item_payload = drylab_to_zotero_item(
            paper_data,
            collection_key=collection_key,
            extra_tags=extra_tags,
        )

        if mock:
            mock_key = f"MOCK_{hashlib.md5(title.encode('utf-8')).hexdigest()[:8].upper()}"
            return {
                "status": "CREATED_MOCK" if not existing_item else "UPDATED_MOCK",
                "zotero_key": mock_key,
                "zotero_url": f"https://www.zotero.org/users/{self.user_id or 19512240}/items/{mock_key}",
                "title": title,
                "doi": doi,
                "collection": item_payload["collections"][0] if item_payload["collections"] else None,
                "tags": [t["tag"] for t in item_payload["tags"]],
                "pdf_attached": bool(attach_pdf and (paper_data.get("pdf_url") or paper_data.get("pdf_path"))),
                "audit_note_attached": attach_audit_note,
            }

        if not self.is_configured():
            return {
                "status": "SKIPPED_NOT_CONFIGURED",
                "reason": "ZOTERO_API_KEY or ZOTERO_USER_ID not provided.",
                "title": title,
            }

        # 1. Create or Update Item in Zotero
        if existing_item:
            item_key = existing_item.get("key") or existing_item.get("data", {}).get("key")
            action = "UPDATED"
            # Update tags and collections
            current_data = existing_item.get("data", {})
            current_tags = current_data.get("tags", [])
            for new_t in item_payload["tags"]:
                if not any(t.get("tag") == new_t["tag"] for t in current_tags):
                    current_tags.append(new_t)
            current_data["tags"] = current_tags

            # Merge collections
            merged_cols = list(set(current_data.get("collections", []) + item_payload["collections"]))
            current_data["collections"] = merged_cols

            update_url = f"{ZOTERO_API_BASE}/users/{self.user_id}/items/{item_key}"
            version = existing_item.get("version") or existing_item.get("data", {}).get("version", 0)
            headers = {**self._headers(), "If-Unmodified-Since-Version": str(version)}
            req = urllib.request.Request(
                update_url,
                data=json.dumps(current_data).encode("utf-8"),
                headers=headers,
                method="PUT",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s):
                    pass
            except Exception:
                pass
        else:
            action = "CREATED"
            create_url = f"{ZOTERO_API_BASE}/users/{self.user_id}/items"
            req = urllib.request.Request(
                create_url,
                data=json.dumps([item_payload]).encode("utf-8"),
                headers=self._headers(),
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    successes = resp_data.get("success", {})
                    item_key = successes.get("0") or list(successes.values())[0] if successes else None
            except Exception as exc:
                return {
                    "status": "ERROR",
                    "error": str(exc),
                    "title": title,
                }

        if not item_key:
            return {"status": "ERROR_NO_ITEM_KEY", "title": title}

        # 2. Attach PDF as linked URL child item
        pdf_attached = False
        pdf_target = paper_data.get("pdf_url") or paper_data.get("pdf_path")
        if attach_pdf and pdf_target:
            pdf_payload = {
                "itemType": "attachment",
                "parentItem": item_key,
                "linkMode": "linked_url",
                "title": f"Open Access Full-Text ({Path(pdf_target).name})",
                "url": str(pdf_target),
                "contentType": "application/pdf",
                "tags": [{"tag": "AI-DryLab-PDF"}],
            }
            attach_url = f"{ZOTERO_API_BASE}/users/{self.user_id}/items"
            req_att = urllib.request.Request(
                attach_url,
                data=json.dumps([pdf_payload]).encode("utf-8"),
                headers=self._headers(),
                method="POST",
            )
            try:
                with urllib.request.urlopen(req_att, timeout=self.timeout_s):
                    pdf_attached = True
            except Exception:
                pass

        # 3. Attach DryLab Verification Audit Note
        audit_note_attached = False
        if attach_audit_note:
            note_html = (
                f"<h3>🔬 AI DryResearchLab Scholarly Provenance Gate</h3>"
                f"<p><b>Verification Status:</b> {paper_data.get('status', 'VERIFIED_REAL')}</p>"
                f"<p><b>Confidence:</b> {paper_data.get('confidence', 1.0)}</p>"
                f"<p><b>Registry:</b> {paper_data.get('source_registry', 'Crossref')}</p>"
                f"<p><b>DOI:</b> <a href='https://doi.org/{doi}'>{doi}</a></p>"
                f"<p><b>Local PDF:</b> <code>{paper_data.get('pdf_path', '-')}</code></p>"
                f"<p><b>PDF SHA-256:</b> <code>{paper_data.get('pdf_sha256', '-')}</code></p>"
                f"<p><i>Synchronized autonomously by Antigravity CLI at {dt.datetime.now().isoformat()}</i></p>"
            )
            note_payload = {
                "itemType": "note",
                "parentItem": item_key,
                "note": note_html,
                "tags": [{"tag": "AI-DryLab-Audit"}],
            }
            note_url = f"{ZOTERO_API_BASE}/users/{self.user_id}/items"
            req_note = urllib.request.Request(
                note_url,
                data=json.dumps([note_payload]).encode("utf-8"),
                headers=self._headers(),
                method="POST",
            )
            try:
                with urllib.request.urlopen(req_note, timeout=self.timeout_s):
                    audit_note_attached = True
            except Exception:
                pass

        return {
            "status": f"{action}_SUCCESS",
            "zotero_key": item_key,
            "zotero_url": f"https://www.zotero.org/users/{self.user_id}/items/{item_key}",
            "title": title,
            "doi": doi,
            "collection": item_payload["collections"][0] if item_payload["collections"] else None,
            "tags": [t["tag"] for t in item_payload["tags"]],
            "pdf_attached": pdf_attached,
            "audit_note_attached": audit_note_attached,
        }
