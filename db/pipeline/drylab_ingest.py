"""arXiv Atom API 조회 및 파싱 모듈 (표준 라이브러리 전용).

드라이랩 파이프라인 최전단 문헌 수집 계층(ARCHITECTURE §1 6번 항목).
TASK_PLAN-20260916-drylab-ingest.md 공개 계약 준수.

외부 서드파티 라이브러리(requests, feedparser, bs4 등) 없이 파이썬 표준 라이브러리만 사용한다.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "build_arxiv_url",
    "fetch",
    "parse_arxiv_atom",
    "search_arxiv",
    "save_papers_to_experiment",
    "default_root",
]

ARXIV_API_BASE = "http://export.arxiv.org/api/query"
DEFAULT_USER_AGENT = "DryLab/1.0"
ATOM_NS = "http://www.w3.org/2005/Atom"
ARXIV_NS = "http://arxiv.org/schemas/atom"


def default_root() -> Path:
    """DRYLAB_ROOT 환경변수 우선, 미설정 시 저장소 루트 추론."""
    root = os.environ.get("DRYLAB_ROOT", "")
    if root:
        return Path(root)
    # this file: <root>/shared-services/libs/drylab_ingest.py
    return Path(__file__).resolve().parents[2]


def build_arxiv_url(
    query: str,
    *,
    start: int = 0,
    max_results: int = 10,
    sort_by: str = "relevance",
    sort_order: str = "descending",
) -> str:
    """arXiv API 쿼리 URL을 RFC 3986 규격으로 안전하게 조합한다."""
    params = {
        "search_query": query,
        "start": str(start),
        "max_results": str(max_results),
        "sortBy": sort_by,
        "sortOrder": sort_order,
    }
    encoded = urllib.parse.urlencode(params)
    return f"{ARXIV_API_BASE}?{encoded}"


def fetch(
    url: str,
    *,
    timeout: float = 10.0,
    user_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """HTTP GET 요청을 수행하며, 실패 시 예외를 던지지 않고 에러 딕셔너리를 반환한다.

    반환 규격:
      성공: {"ok": True, "status_code": int, "data": str}
      실패: {"ok": False, "error": str, "status_code": Optional[int]}
    """
    ua = user_agent if user_agent is not None else DEFAULT_USER_AGENT
    req = urllib.request.Request(
        url,
        headers={"User-Agent": ua},
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status_code = getattr(resp, "status", getattr(resp, "code", 200))
            raw_bytes = resp.read()
            data = raw_bytes.decode("utf-8", errors="replace")
            return {
                "ok": True,
                "status_code": int(status_code),
                "data": data,
            }
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "status_code": exc.code,
        }
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", str(exc))
        return {
            "ok": False,
            "error": f"URLError: {reason}",
            "status_code": None,
        }
    except (TimeoutError, OSError) as exc:
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "status_code": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"Unexpected error: {exc}",
            "status_code": None,
        }


def fetch_arxiv(
    query: str,
    *,
    start: int = 0,
    max_results: int = 10,
    sort_by: str = "relevance",
    sort_order: str = "descending",
    timeout: float = 10.0,
    user_agent: Optional[str] = None,
) -> Dict[str, Any]:
    """arXiv 쿼리를 URL로 조합하여 fetch를 수행한다 (R2 예외 비전파)."""
    url = build_arxiv_url(
        query,
        start=start,
        max_results=max_results,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    return fetch(url, timeout=timeout, user_agent=user_agent)


def _find_elem(parent: ET.Element, tag_name: str) -> Optional[ET.Element]:
    elem = parent.find(f"{{{ATOM_NS}}}{tag_name}")
    if elem is None:
        elem = parent.find(tag_name)
    return elem


def _findall_elem(parent: ET.Element, tag_name: str) -> List[ET.Element]:
    elems = parent.findall(f"{{{ATOM_NS}}}{tag_name}")
    if not elems:
        elems = parent.findall(tag_name)
    return elems


def _clean_text(raw: Optional[str]) -> str:
    if not raw:
        return ""
    return " ".join(raw.split()).strip()


def parse_arxiv_atom(xml_data: str | bytes) -> List[Dict[str, Any]]:
    """Atom 1.0 XML 피드를 파싱하여 논문 메타데이터 리스트를 반환한다.

    각 항목 딕셔너리 필수 키:
      - 'arxiv_id': str (예: '2301.00001v1')
      - 'title': str (공백 정규화된 제목)
      - 'summary': str (공백 정규화된 요약문)
      - 'published': str (ISO 8601 발행일)
      - 'authors': List[str] (저자명 리스트)
      - 'links': Optional[Dict[str, str]] (pdf, alternate 등 링크 맵)
    """
    if isinstance(xml_data, str):
        if not xml_data.strip():
            return []
        raw_bytes = xml_data.encode("utf-8")
    elif isinstance(xml_data, (bytes, bytearray)):
        if not xml_data.strip():
            return []
        raw_bytes = bytes(xml_data)
    else:
        return []

    root = ET.fromstring(raw_bytes)

    # entry 검색: Atom 네임스페이스 우선, 미지정 시 태그명 fallback
    entries = root.findall(f"{{{ATOM_NS}}}entry")
    if not entries:
        entries = root.findall("entry")
    if not entries and root.tag in ("entry", f"{{{ATOM_NS}}}entry"):
        entries = [root]

    papers: List[Dict[str, Any]] = []

    for entry in entries:
        # arxiv_id
        id_elem = _find_elem(entry, "id")
        raw_id = id_elem.text.strip() if (id_elem is not None and id_elem.text) else ""
        arxiv_id = raw_id
        if "/abs/" in arxiv_id:
            arxiv_id = arxiv_id.split("/abs/")[-1]
        if arxiv_id.startswith("arxiv:"):
            arxiv_id = arxiv_id[6:]
        arxiv_id = arxiv_id.split("?")[0].strip()

        # title
        title_elem = _find_elem(entry, "title")
        title = _clean_text(title_elem.text if title_elem is not None else "")

        # summary
        summary_elem = _find_elem(entry, "summary")
        summary = _clean_text(summary_elem.text if summary_elem is not None else "")

        # published
        pub_elem = _find_elem(entry, "published")
        published = pub_elem.text.strip() if (pub_elem is not None and pub_elem.text) else ""

        # authors
        authors: List[str] = []
        for auth_elem in _findall_elem(entry, "author"):
            name_elem = _find_elem(auth_elem, "name")
            if name_elem is not None and name_elem.text:
                cleaned_name = _clean_text(name_elem.text)
                if cleaned_name:
                    authors.append(cleaned_name)

        # links
        links: Dict[str, str] = {}
        for link_elem in _findall_elem(entry, "link"):
            href = link_elem.attrib.get("href", "").strip()
            rel = link_elem.attrib.get("rel", "").strip()
            title_attr = link_elem.attrib.get("title", "").strip().lower()
            type_attr = link_elem.attrib.get("type", "").strip().lower()

            if not href:
                continue

            if rel:
                links[rel] = href
            if title_attr == "pdf" or type_attr == "application/pdf" or href.endswith(".pdf"):
                links["pdf"] = href
            elif not rel and "link" not in links:
                links["link"] = href

        paper: Dict[str, Any] = {
            "arxiv_id": arxiv_id,
            "title": title,
            "summary": summary,
            "published": published,
            "authors": authors,
            "links": links if links else None,
        }
        papers.append(paper)

    return papers


def search_arxiv(
    query: str = "",
    *,
    start: int = 0,
    max_results: int = 10,
    timeout: float = 10.0,
    xml_content: Optional[str | bytes] = None,
) -> Dict[str, Any]:
    """arXiv 검색 및 파싱의 고수준 진입점.

    xml_content가 제공되면 네트워크 fetch 없이 오프라인 파싱을 즉시 수행한다.
    반환 규격:
      성공: {"ok": True, "count": int, "papers": List[Dict[str, Any]]}
      실패 시: {"ok": False, "error": str, "papers": []}
    """
    if xml_content is not None:
        try:
            papers = parse_arxiv_atom(xml_content)
            return {
                "ok": True,
                "count": len(papers),
                "papers": papers,
            }
        except Exception as exc:
            return {
                "ok": False,
                "error": f"Parse error: {exc}",
                "papers": [],
            }

    url = build_arxiv_url(query, start=start, max_results=max_results)
    res = fetch(url, timeout=timeout)
    if not res.get("ok"):
        return {
            "ok": False,
            "error": res.get("error", "Network fetch failed"),
            "papers": [],
        }

    try:
        papers = parse_arxiv_atom(res["data"])
        return {
            "ok": True,
            "count": len(papers),
            "papers": papers,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"Parse error: {exc}",
            "papers": [],
        }


def save_papers_to_experiment(
    exp_dir: Path,
    papers: List[Dict[str, Any]],
    filename: str = "papers.json",
) -> Path:
    """수집된 논문 목록을 대상 실험 디렉터리에 UTF-8 JSON 파일로 저장한다."""
    target_dir = Path(exp_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / filename
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(papers, f, ensure_ascii=False, indent=2)
    return out_path
