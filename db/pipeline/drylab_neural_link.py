#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drylab_neural_link.py — Live Neural Link 마더박스 코어 라이브러리 (v3.1 W1-6).

단일 진실 소스: $NEURAL_LINK_ROOT/ (DryLab 내 knowledge/neural-link 심볼릭)
4단계 파이프라인:
  A. 증분 스캐너 & 결정론적 분류기 (PUBLIC / INTERNAL / CONFIDENTIAL)
  B. 1차 링킹 (명시적 참조 = EVID-REC, previous_sha256, PMID/DOI/UniProt, WO-*, [[wikilinks]])
  C. 노드/엣지 스키마: FILE, ENTITY, WIKI_PAGE (믿음 앵커 노드), CLUSTER
  D. 대외비 4경로 차단 게이트 & 라벨 전파 군집화
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

_LIBS_DIR = Path(__file__).resolve().parent
if str(_LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(_LIBS_DIR))

from drylab_db_guard import connect_guarded  # noqa: E402

# 워크스페이스 루트 탐색
REPO_ROOT = Path(__file__).resolve().parents[2]
DRYLAB_WORKSPACE_ROOT = Path(os.environ.get("DRYLAB_WORKSPACE_ROOT", str(REPO_ROOT.parent)))

# 마더박스 기본 경로: $NEURAL_LINK_ROOT 또는 knowledge/neural-link
MOTHERBOX_ROOT = (DRYLAB_WORKSPACE_ROOT / "neural-link") if (DRYLAB_WORKSPACE_ROOT / "neural-link").exists() else (REPO_ROOT / "knowledge" / "neural-link")
ACCESS_STATE_FILE = MOTHERBOX_ROOT / "access" / "ACCESS_STATE.json"
REGISTRY_DB = MOTHERBOX_ROOT / "registry" / "registry.sqlite"
COMMUNITIES_DIR = MOTHERBOX_ROOT / "communities"

# 등급 상수
PUBLIC = "PUBLIC"
INTERNAL = "INTERNAL"
CONFIDENTIAL = "CONFIDENTIAL"
GRADES = (PUBLIC, INTERNAL, CONFIDENTIAL)

# 노드 유형 상수
NODE_FILE = "FILE"
NODE_ENTITY = "ENTITY"
NODE_WIKI_PAGE = "WIKI_PAGE"
NODE_CLUSTER = "CLUSTER"

# 대외비 패턴 (정규식 / 글로브)
CONFIDENTIAL_GLOBS = [
    "**/credentials*",
    "**/*-creds/**",
    "**/secrets/**",
    "**/.env*",
    "**/*token*.json",
    "**/*api_key*",
]
SECRET_REGEXES = [
    re.compile(r"(?:api[_-]?key|secret|token|password|auth[_-]?key)\s*[:=]\s*['\"]?([A-Za-z0-9_-]{16,})['\"]?", re.IGNORECASE),
    re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"),
    re.compile(r"ghp_[A-Za-z0-9]{36}"),
]

# 엔티티 추출 정규식
RE_PMID = re.compile(r"\bPMID:?\s*(\d{7,8})\b", re.IGNORECASE)
RE_DOI = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
RE_UNIPROT = re.compile(r"\b(?:UniProt:)?([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2})\b")
RE_EVID = re.compile(r"\b(EXP-[A-Za-z0-9_-]+|EVID-REC-[A-Za-z0-9_-]+)\b")
# Wikilink target starts with a letter; do not parse numeric code indexes such as arr[[1]].
RE_WIKILINK = re.compile(r"\[\[([A-Za-z][A-Za-z0-9_.:-]*)\]\]")
# WO identifiers need at least two alphanumeric characters after WO- (e.g. WO-07, not WO-5).
RE_WO = re.compile(r"\b(WO-(?=[A-Za-z0-9_-]*[A-Za-z0-9])[A-Za-z0-9_-]{2,})\b")


# ============================================================================
# §1 대외비 4경로 차단 게이트 & 접근 토큰 관리
# ============================================================================

def is_confidential_path(path_str: str) -> bool:
    """경로 기반 결정론적 CONFIDENTIAL 판정."""
    p_norm = path_str.replace("\\", "/").lower()
    for pat in CONFIDENTIAL_GLOBS:
        raw_pat = pat.replace("**/", "").replace("/**", "").lower()
        if raw_pat.strip("*") in p_norm:
            return True
    if any(k in p_norm for k in ["credential", "-creds", "secret", ".env", "token.json"]):
        return True
    return False


def classify_document(path: Path | str, content: Optional[str] = None) -> str:
    """결정론적 3단계 등급 분류기 (Fail-Closed)."""
    p_str = str(path)
    if is_confidential_path(p_str):
        return CONFIDENTIAL

    if content is None:
        try:
            p_obj = Path(path)
            if p_obj.exists() and p_obj.is_file() and p_obj.stat().st_size < 5 * 1024 * 1024:
                content = p_obj.read_text(encoding="utf-8", errors="replace")
        except Exception:
            content = ""

    if content:
        # 본문 내 시크릿 패턴 검사
        for rx in SECRET_REGEXES:
            if rx.search(content):
                return CONFIDENTIAL
        # frontmatter 수동 지정 검사
        if re.search(r"(?m)^classification:\s*[\"']?confidential[\"']?", content, re.IGNORECASE):
            return CONFIDENTIAL
        if "[CONF]" in content[:500]:
            return CONFIDENTIAL

    # 경로 분류학
    norm = p_str.replace("\\", "/")
    if any(x in norm for x in ["evidence", "papers", "control", "experiments", "agents"]):
        return INTERNAL

    return PUBLIC


def get_access_state() -> Dict[str, Any]:
    """ACCESS_STATE.json 조회."""
    if not ACCESS_STATE_FILE.exists():
        return {"unlocked": False, "expires_at": None, "session_id": None}
    try:
        data = json.loads(ACCESS_STATE_FILE.read_text(encoding="utf-8"))
        exp = data.get("expires_at")
        if exp:
            dt_exp = datetime.datetime.fromisoformat(exp)
            if datetime.datetime.now(datetime.timezone.utc) > dt_exp:
                return {"unlocked": False, "expires_at": None, "session_id": None, "expired": True}
        return data
    except Exception:
        return {"unlocked": False, "expires_at": None, "session_id": None}


def unlock_access(ttl_minutes: int = 15, session_id: str = "commander") -> Dict[str, Any]:
    """사령부 명시적 열람 토큰 발급."""
    ACCESS_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    exp = now + datetime.timedelta(minutes=ttl_minutes)
    state = {
        "unlocked": True,
        "issued_at": now.isoformat(),
        "expires_at": exp.isoformat(),
        "ttl_minutes": ttl_minutes,
        "session_id": session_id,
    }
    ACCESS_STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def lock_access() -> Dict[str, Any]:
    """열람 토큰 즉시 폐기."""
    if ACCESS_STATE_FILE.exists():
        try:
            ACCESS_STATE_FILE.unlink()
        except Exception:
            pass
    return {"unlocked": False, "locked_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}


def mask_content_if_confidential(path: str, content: str) -> str:
    """토큰 없는 일반 세션에서 CONFIDENTIAL 내용 블랭크화."""
    if is_external_index_root(path):
        # 외부 경로는 워크스페이스 분류학에 걸리지 않아 PUBLIC으로 떨어지므로
        # 외부 등급 체계를 쓴다 (M1: mask 우회 차단).
        grade = external_effective_grade(path, content or "")
    else:
        grade = classify_document(path, content)
    if grade != CONFIDENTIAL:
        return content
    st = get_access_state()
    if st.get("unlocked") is True:
        return content
    return f"[CONFIDENTIAL — 콘텐츠 비공개 (경로: {Path(path).name}, 열람은 drylab unlock --ttl 필요)]"


# ============================================================================
# §2 1차 링킹 및 엔티티 파서
# ============================================================================

def parse_explicit_references(text: str) -> Dict[str, List[str]]:
    """본문에서 명시적 근거/엔티티/위키링크 역파싱."""
    pmids = sorted(set(RE_PMID.findall(text)))
    dois = sorted(set(RE_DOI.findall(text)))
    uniprots = sorted(set(m[0] for m in RE_UNIPROT.findall(text) if len(m[0]) in (6, 10)))
    evids = sorted(set(RE_EVID.findall(text)))
    wikilinks = sorted(set(RE_WIKILINK.findall(text)))
    wos = sorted(set(RE_WO.findall(text)))

    return {
        "pmids": pmids,
        "dois": dois,
        "uniprots": uniprots,
        "evids": evids,
        "wikilinks": wikilinks,
        "wos": wos,
    }


# ============================================================================
# §3 SQLite 마더박스 레지스트리 (단일 진실 소스)
# ============================================================================

def init_registry_db(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """파생 레지스트리 DB 스키마 초기화 (단일 가드 및 DDL 파일 사용)."""
    path = db_path or REGISTRY_DB
    return connect_guarded(
        path,
        "neural",
        wal=True,
        foreign_keys=True,
        init_if_empty=True,
    )


# 하위 호환성 및 OMP/외부 러너 호출 표준 별칭
get_connection = init_registry_db


def upsert_node(conn: sqlite3.Connection, node_id: str, node_type: str, name: str,
                grade: str, path: Optional[str] = None, sha256: Optional[str] = None,
                mtime: Optional[float] = None, status: Optional[str] = None,
                metadata: Optional[Dict[str, Any]] = None) -> None:
    """노드 삽입 또는 갱신."""
    meta_s = json.dumps(metadata or {}, ensure_ascii=False)
    with conn:
        conn.execute("""
            INSERT INTO nodes (node_id, node_type, name, path, grade, sha256, mtime, status, metadata_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(node_id) DO UPDATE SET
                node_type=excluded.node_type,
                name=excluded.name,
                path=excluded.path,
                grade=excluded.grade,
                sha256=excluded.sha256,
                mtime=excluded.mtime,
                status=excluded.status,
                metadata_json=excluded.metadata_json;
        """, (node_id, node_type, name, path, grade, sha256, mtime, status, meta_s))


def upsert_edge(conn: sqlite3.Connection, source_id: str, target_id: str, relation: str,
                weight: float = 1.0, evidence_text: str = "") -> None:
    """엣지 삽입 또는 갱신."""
    edge_id = f"{source_id}->{relation}->{target_id}"
    with conn:
        conn.execute("""
            INSERT INTO edges (edge_id, source_id, target_id, relation, weight, evidence_text)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(edge_id) DO UPDATE SET
                weight=excluded.weight,
                evidence_text=excluded.evidence_text;
        """, (edge_id, source_id, target_id, relation, weight, evidence_text))


# ============================================================================
# §4 증분 스캔 & 1차 링킹 파이프라인
# ============================================================================

#: 색인 제외 디렉터리 — 의존성·가상환경·VCS·캐시·생성물 미러만 해당한다.
#: `dist`/`build`/`scratch` 처럼 연구 산출물일 수도 있는 이름은 넣지 않는다
#: (2026-11-13 실측: 백업 레지스트리 82,462 노드 중 해당 이름의 자체 기여 0건).
_INDEX_EXCLUDED_DIR_NAMES = frozenset({
    ".git", "__pycache__", ".cache", ".obsidian", "node_modules",
    "site-packages", "dist-packages", "venv",
})

#: graft 컨텍스트 그래프는 원본 파일마다 생성물 미러(`graft/`)를 찍는다. 그것을 색인하면
#: 같은 지식이 2배가 된다(2026-11-13 실측: 미러 1,262개 .md → 클러스터 651→1,324).
#: 이름만으로 제외하면 연구 디렉터리 `graft/`까지 막히므로, **생성물 마커가 있는**
#: graft 트리만 제외한다. 저장소 루트의 `graft/`는 graft 도구의 출력 위치라 항상 미러다.
_GRAFT_MIRROR_MARKERS = (".graph", ".cache")


def is_generated_mirror(path: Path | str) -> bool:
    """graft 같은 생성물 미러 트리인가 — 마커 있거나 저장소 루트 `graft/` 아래."""
    p = Path(path)
    parts = p.parts
    if parts and parts[0] == "graft":
        return True
    for parent in (p, *p.parents):
        if parent.name == "graft" and any((parent / marker).is_dir() for marker in _GRAFT_MIRROR_MARKERS):
            return True
    return False


# 사용자가 명시적으로 승인한 외부 인제스트 루트 (2026-12-08 승인).
# 이 접두사 아래만 external-mount blanket-ban의 예외다. 그 외 <external-mount>/* 는
# 여전히 제외된다 (test_watcher_roots_have_no_external_mounts 불변).
EXTERNAL_INDEX_ALLOWLIST: Tuple[str, ...] = tuple(
    filter(None, os.environ.get("NEURAL_EXTERNAL_INDEX_ALLOWLIST", "").split(":"))
)


def is_external_index_root(path: Path | str) -> bool:
    """사용자 승인 외부 인제스트 루트인가."""
    s = str(path)
    return any(s == r or s.startswith(r + "/") for r in EXTERNAL_INDEX_ALLOWLIST)


def external_grade_for(path: Path | str) -> str:
    """외부 루트 등급 정책 — 기본 INTERNAL, 민감 키워드는 CONFIDENTIAL.

    외부 경로는 classify_document의 워크스페이스 규칙에 걸리지 않아 PUBLIC으로
    떨어지므로, 외부 인제스트는 반드시 이 함수를 쓴다 (fail-closed).
    """
    s = str(path).lower()
    for kw in ("confidential", "대외비", "이력서", "resume", "cv_",
               "credential", "-creds", "secret", "token.json", ".env",
               "급여", "salary", "주민등록", "통장"):
        if kw in s:
            return CONFIDENTIAL
    return INTERNAL


def external_effective_grade(path: Path | str, content: str = "") -> str:
    """외부 경로 최종 등급 — 경로 등급 + 본문 시크릿 검사 (M1 단일 정본).

    mask·keeper·외부 러너가 각자 SECRET_REGEXES를 돌리면 판정이 어긋나므로
    여기로 모은다. content가 비어 있으면 경로 등급만 반환한다.
    """
    grade = external_grade_for(path)
    if grade != CONFIDENTIAL and content and any(rx.search(content) for rx in SECRET_REGEXES):
        return CONFIDENTIAL
    return grade


def is_index_excluded_path(path: Path | str) -> bool:
    """색인 제외 경로인가 — site-packages, .venv*, *-venv 등 패키지/가상환경 트리.

    신경망 색인의 단일 판정 함수다. keeper·watcher·멀티루트 스캐너·`scan_and_index_file`
    가 모두 이 함수를 쓴다(중복 구현 금지).
    """
    p = Path(path)
    # 외장 마운트(external-mount)는 색인/감시 대상이 아니다 — 대량의 가상환경/사본이
    # 섞여 들어와 inotify 큐 오버플로우를 유발한다 (2026-12-08 대응).
    # 단, 사용자가 명시 승인한 EXTERNAL_INDEX_ALLOWLIST 접두사는 예외다.
    if str(p).startswith("<external-mount>/") and not is_external_index_root(p):
        return True
    if any(
        # .venv-py312, .venv-crawl, mhcflurry-venv, vina-venv ...
        part in _INDEX_EXCLUDED_DIR_NAMES or part.startswith(".venv") or part.endswith("-venv")
        for part in p.parts
    ):
        return True
    return is_generated_mirror(path)


#: `closeout_session.py` 가 자유 서술 요약에 붙이는 라벨. 이 라벨이 있는 ELN 노트는
#: 검증된 사실이 아니므로 `verified: false` 로 색인해 다음 세션의 인용 자기강화를 막는다.
UNVERIFIED_SUMMARY_MARKER = "제공된 작업 요약 (미검증)"
_ELN_PATH_PREFIXES = (
    "knowledge/dev_labnotes/",
    "knowledge/bio_labnotes/",
)


def eln_verification_metadata(rel: str, text: str) -> Dict[str, Any]:
    """ELN 노트 메타데이터 — 미검증 요약이면 verified:false 를 붙인다."""
    if not rel.startswith(_ELN_PATH_PREFIXES) or UNVERIFIED_SUMMARY_MARKER not in text:
        return {}
    return {"verified": False, "unverified_reason": "dev_eln_summary"}


def is_node_verified(metadata_json: Optional[str]) -> bool:
    """노드 메타데이터 기준 검증 여부 — 라벨이 없으면 기존 동작대로 검증된 것으로 본다."""
    try:
        return json.loads(metadata_json or "{}").get("verified", True) is not False
    except (TypeError, ValueError):
        return True


def scan_and_index_file(conn: sqlite3.Connection, file_path: Path, root_path: Path) -> Dict[str, Any]:
    if is_index_excluded_path(file_path):
        # 어떤 호출자(keeper·watcher·수동 스크립트)도 유령 노드를 다시 넣지 못하게 막는다.
        return {"file": str(file_path), "grade": None, "links": 0, "status": "skipped"}
    try:
        rel = str(file_path.relative_to(root_path))
    except ValueError:
        rel = None
        for ns, w_root in [
            ("berkana", Path(os.environ.get("LEGACY_WORKSPACE_ROOT", str(DRYLAB_WORKSPACE_ROOT / "workspace")))),
            ("cih", Path(os.environ.get("CIH_ROOT", str(DRYLAB_WORKSPACE_ROOT / "CIH_OfficeOS")))),
            ("workspace", Path(os.environ.get("WORKSPACE_ROOT", str(DRYLAB_WORKSPACE_ROOT / "unified-workspace")))),
            ("companyos", Path(os.environ.get("COMPANYOS_ROOT", str(DRYLAB_WORKSPACE_ROOT / "company-workspace")))),
            ("aihub", Path(os.environ.get("AIHUB_ROOT", str(REPO_ROOT.parent / "AI_hub")))),
        ]:
            try:
                rel = f"{ns}:{str(file_path.relative_to(w_root))}"
                break
            except ValueError:
                pass
        if rel is None:
            rel = str(file_path)
    if is_external_index_root(file_path) and external_grade_for(str(file_path)) == CONFIDENTIAL:
        # 외부 대외비는 keeper 공통 경로로 들어와도 읽기 전에 스킵한다 (M1).
        return {"file": str(file_path), "grade": CONFIDENTIAL, "links": 0, "status": "skipped"}
    if is_confidential_path(str(file_path)):
        # 대외비 경로는 읽기 전에 건드리지 않는다 — 바이트를 읽는 순간 비밀을
        # 메모리에 올리고(권한 없는 파일은 전체 증분 색인까지 중단시킨다).
        return {"file": str(file_path), "grade": CONFIDENTIAL, "links": 0, "status": "skipped"}
    try:
        mtime = file_path.stat().st_mtime
        raw_bytes = file_path.read_bytes()
    except OSError:
        # 권한 없음 등 읽을 수 없는 파일 하나가 전체 증분 색인을 중단시키지 않는다.
        return {"file": str(file_path), "grade": None, "links": 0, "status": "skipped"}
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    text = ""
    is_text = False
    try:
        text = raw_bytes.decode("utf-8")
        is_text = True
    except UnicodeDecodeError:
        text = ""

    grade = classify_document(rel, text if is_text else "")
    if is_external_index_root(file_path):
        # 외부 경로는 워크스페이스 분류학에 걸리지 않아 PUBLIC으로 떨어지므로
        # 외부 등급 체계를 쓴다 (M1: PUBLIC 강등 차단). 본문 시크릿도 검사.
        grade = external_effective_grade(str(file_path), text if is_text else "")

    # 노드 유형 판정
    node_type = NODE_FILE
    status = "indexed"
    node_id = f"file:{rel}"

    if rel.startswith("knowledge/wiki/") and rel.endswith(".md"):
        node_type = NODE_WIKI_PAGE
        # 위키 frontmatter status 파싱
        m = re.search(r"^status:\s*\"?([a-zA-Z0-9_-]+)\"?", text, re.M)
        status = m.group(1) if m else "anchored"
        node_id = f"wiki:{file_path.stem}"

    upsert_node(conn, node_id=node_id, node_type=node_type, name=file_path.name,
                path=rel, grade=grade, sha256=sha256, mtime=mtime, status=status,
                metadata=eln_verification_metadata(rel, text if is_text else ""))

    if not is_text or grade == CONFIDENTIAL:
        # CONFIDENTIAL 문서는 본문 역파싱 배제 (경로 메타만 유지)
        return {"file": rel, "grade": grade, "links": 0, "status": status}

    # 1차 명시적 링크 파싱
    refs = parse_explicit_references(text)
    edge_count = 0

    # 1. Wiki [[링크]]
    for w in refs["wikilinks"]:
        target_id = f"wiki:{w}"
        # 타깃 엔티티 노드 보장
        upsert_node(conn, node_id=target_id, node_type=NODE_WIKI_PAGE, name=w, grade=INTERNAL)
        upsert_edge(conn, source_id=node_id, target_id=target_id, relation="wikilink", weight=1.0)
        edge_count += 1

    # 2. EVID-REC / EXP 상호 인용
    for ev in refs["evids"]:
        target_id = f"evidence:{ev}"
        upsert_node(conn, node_id=target_id, node_type=NODE_ENTITY, name=ev, grade=INTERNAL)
        upsert_edge(conn, source_id=node_id, target_id=target_id, relation="cites", weight=1.0)
        edge_count += 1

    # 3. UniProt
    for up in refs["uniprots"]:
        target_id = f"uniprot:{up}"
        upsert_node(conn, node_id=target_id, node_type=NODE_ENTITY, name=up, grade=PUBLIC)
        upsert_edge(conn, source_id=node_id, target_id=target_id, relation="ontology", weight=0.9)
        edge_count += 1

    # 4. PMID
    for pm in refs["pmids"]:
        target_id = f"pmid:{pm}"
        upsert_node(conn, node_id=target_id, node_type=NODE_ENTITY, name=pm, grade=PUBLIC)
        upsert_edge(conn, source_id=node_id, target_id=target_id, relation="cites_paper", weight=0.9)
        edge_count += 1

    # 5. WO 디스패치
    for wo in refs["wos"]:
        target_id = f"dispatch:{wo}"
        upsert_node(conn, node_id=target_id, node_type=NODE_ENTITY, name=wo, grade=INTERNAL)
        upsert_edge(conn, source_id=node_id, target_id=target_id, relation="dispatch", weight=1.0)
        edge_count += 1

    return {"file": rel, "grade": grade, "links": edge_count, "status": status}


# ============================================================================
# §5 라벨 전파 군집화 (Label Propagation Community Detection)
# ============================================================================

#: 모든 연구를 한꺼번에 언급하는 집계·감사 산출물. 이런 파일이 군집 입력에 들어오면
#: 만능 허브가 되어 독립 연구가 한 군집으로 붕괴한다(2026-11-13 실측: MANIFEST.json이
#: EXP 866개 중 707개와 연결 → cluster_1 961 nodes 단일 군집).
CLUSTER_EXCLUDED_ARTIFACT_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(r"(?:^|/)evidence/MANIFEST\.json$"),
    re.compile(r"(?:^|/)evidence/audits/"),
    re.compile(r"(?:^|/)knowledge/wiki/(?:INDEX\.yaml|GAPS\.md)$"),
)

#: '언급(cites)'은 연구 유사도가 아니다 — 같은 증거를 인용했다고 같은 연구가 되지 않는다.
CLUSTER_EXCLUDED_RELATIONS = frozenset({"cites"})

#: 패키지/가상환경 트리는 연구 자산이 아니다(외부 라이브러리 소스가 그래프를 덮는다).
CLUSTER_EXCLUDED_PATH_PARTS = frozenset({
    ".venv", "venv", "site-packages", "dist-packages", "node_modules", "__pycache__",
})

#: 외장 마운트의 절대 경로는 다른 프로젝트의 사본·재클론이다(이 저장소 사본 포함).
#: 네임스페이스 자산(berkana:/cih:/workspace:/aihub:)은 큐레이션된 브릿지이므로 유지한다.
CLUSTER_EXCLUDED_ABSOLUTE_PATHS = ("/",)

#: 참조 어휘(단백질/문헌 ID)는 여러 연구가 공유하는 온톨로지이지 연구 단위가 아니다.
CLUSTER_EXCLUDED_NODE_PREFIXES = ("uniprot:", "pmid:", "doi:")

#: 타 OS 브릿지 네임스페이스는 리콜용 색인 자산이다 — 이 랩의 연구 커뮤니티가 아니다.
CLUSTER_EXCLUDED_NAMESPACES = ("berkana:", "cih:", "workspace:", "aihub:")

#: 연구 단위를 읽을 산출물 ID 접두사 (저장소 명명 규칙: <PREFIX>-<PROGRAM>-<TOPIC>...)
_UNIT_ID_PREFIXES = ("EVID-REC-", "QA-VERDICT-", "REPORT-", "PLAN-", "EXP-", "WLO-", "WO-", "AUDIT-")
_UNIT_STOP = re.compile(r"^(?:\d+|latest|step\d*|phase\d*|p\d+|round\d*|v\d+(?:\.\d+)*|s\d+)$", re.I)
_UNIT_HASH = re.compile(r"^[0-9a-f]{6,}$")


def _is_excluded_cluster_artifact(node_id: str, path: Optional[str]) -> bool:
    """군집 입력에서 배제할 노드인가 — 집계·감사 산출물, 패키지 트리, 참조 어휘."""
    if node_id.startswith(CLUSTER_EXCLUDED_NODE_PREFIXES):
        return True
    for raw in (node_id, path or ""):
        candidate = raw[5:] if raw.startswith("file:") else raw
        if not candidate:
            continue
        if candidate.startswith(CLUSTER_EXCLUDED_ABSOLUTE_PATHS):
            return True
        if candidate.startswith(CLUSTER_EXCLUDED_NAMESPACES):
            return True
        if any(pattern.search(candidate) for pattern in CLUSTER_EXCLUDED_ARTIFACT_PATTERNS):
            return True
        parts = candidate.split("/")
        if parts and parts[0] == "HEAD":   # 과거 색인 버그로 남은 유령 사본
            return True
        if any(part in CLUSTER_EXCLUDED_PATH_PARTS or part.startswith(".venv")
               for part in parts):
            return True
    return False


def research_unit(node_id: str, path: Optional[str] = None) -> str:
    """노드가 속한 연구 단위 키.

    산출물 ID의 프로그램 토큰(<PREFIX>-<PROGRAM>[-<TOPIC>])을 최대 2개 읽고, 소문자
    도구명·날짜·해시·단계 표기(step3, p1, round2 등)가 나오면 거기서 끊는다.
    ID 명명 규칙이 없는 파일은 경로 스코프로 격리해 서로 다른 위치의 자산이
    같은 연구 단위로 합쳐지지 않게 한다.
    """
    id_tail = node_id.split(":", 1)[-1]
    if node_id.startswith("ext:"):
        # 외부 인제스트 네임스페이스 — 루트+최상위 디렉터리로 격리한다 (M3).
        parts = node_id.split(":", 2)
        ns = parts[1] if len(parts) > 1 else ""
        rest = parts[2] if len(parts) > 2 else ""
        top = rest.split("/", 1)[0] if rest else ""
        return f"EXT:{ns}/{top}" if top else f"EXT:{ns}"
    if node_id.startswith("wiki:"):
        return f"WIKI:{id_tail}"
    if node_id.startswith("dispatch:"):
        return f"WO:{id_tail}"

    candidates = [id_tail, Path(id_tail).stem, Path(path).stem if path else ""]
    for candidate in candidates:
        for prefix in _UNIT_ID_PREFIXES:
            if not candidate.startswith(prefix):
                continue
            program: List[str] = []
            for token in candidate[len(prefix):].split("-"):
                # 소문자 도구명(rdkit, simpy, diffdock)은 연구 구분자이므로 유지하고,
                # 숫자·단계·해시 표기에서만 끊는다.
                if (not token or _UNIT_STOP.match(token) or _UNIT_HASH.match(token)):
                    break
                program.append(token)
                if len(program) == 2:
                    break
            if program:
                return "-".join(program)
            break

    scope = (path or "").replace("file:", "").lstrip("/")
    parts = [part for part in scope.split("/") if part]
    if not parts:
        return "UNSCOPED"
    if parts[0] == "run" and len(parts) > 3:       # <external-mount>/<user>/<project>/...
        parts = parts[3:5]
    elif parts[0] in {"mnt", "home"} and len(parts) > 2:   # <root>/<mount>/<project>/...
        parts = parts[2:4]
    else:
        parts = parts[:2]
    return "SCOPE:" + "/".join(parts)


def _propagate_labels(adjacency: Dict[str, Dict[str, float]], members: Sequence[str],
                      max_iter: int) -> List[List[str]]:
    """한 연구 단위 내부에서만 라벨을 전파한다(단위 경계는 넘지 않는다)."""
    member_set = set(members)
    labels: Dict[str, str] = {node: node for node in members}
    for _ in range(max_iter):
        changed = 0
        for node in sorted(members):
            weights: Dict[str, float] = {}
            for neighbour, weight in adjacency.get(node, {}).items():
                if neighbour not in member_set:
                    continue
                weight_sum = weights.get(labels[neighbour], 0.0) + weight
                weights[labels[neighbour]] = weight_sum
            if not weights:
                continue
            best_label = max(weights.items(), key=lambda item: (item[1], item[0]))[0]
            if labels[node] != best_label:
                labels[node] = best_label
                changed += 1
        if changed == 0:
            break

    groups: Dict[str, List[str]] = {}
    for node in members:
        groups.setdefault(labels[node], []).append(node)
    return list(groups.values())


def compute_label_propagation_clusters(conn: sqlite3.Connection, max_iter: int = 15) -> Dict[str, List[str]]:
    """연구 단위로 분할한 라벨 전파 군집화 (Stdlib 기반).

    입력 경계:
      - 집계·감사 산출물(CLUSTER_EXCLUDED_ARTIFACT_PATTERNS)은 노드 자체를 배제한다.
      - 'cites' 엣지(CLUSTER_EXCLUDED_RELATIONS)는 유사도가 아니므로 배제한다.
    분할 단위:
      - research_unit 별로 전파를 분리하므로 서로 다른 연구 단위의 노드는
        같은 군집이 될 수 없다. 단위 내부에서 엣지가 없는 노드는 단위 catch-all
        군집으로 모아 같은 연구의 산출물이 흩어지지 않게 한다.
    """
    node_paths = {row[0]: row[1] for row in conn.execute("SELECT node_id, path FROM nodes")}
    units = {node_id: research_unit(node_id, path)
             for node_id, path in node_paths.items()
             if not _is_excluded_cluster_artifact(node_id, path)}
    if not units:
        return {}

    adjacency: Dict[str, Dict[str, float]] = {}
    for src, dst, weight, relation in conn.execute(
            "SELECT source_id, target_id, weight, relation FROM edges"):
        if relation in CLUSTER_EXCLUDED_RELATIONS or src not in units or dst not in units:
            continue
        src_ext = src.startswith("ext:")
        dst_ext = dst.startswith("ext:")
        if relation == "wikilink" and src_ext != dst_ext:
            # 공유 wiki: 네임스페이스를 통한 외부↔내부 커뮤니티 밀림 차단 (M3).
            # ext↔ext·내부↔내부 링크는 그대로 둔다.
            continue
        adjacency.setdefault(src, {})[dst] = weight
        adjacency.setdefault(dst, {})[src] = weight  # 무방향 그래프 취급

    members_by_unit: Dict[str, List[str]] = {}
    for node_id, unit in units.items():
        members_by_unit.setdefault(unit, []).append(node_id)

    groups: List[Tuple[str, List[str]]] = []
    for unit, members in members_by_unit.items():
        # 단위 경계를 넘는 이웃만 있는 노드는 이 단위 안에서 미연결이다 → catch-all로 모은다.
        linked = [member for member in members
                  if any(units.get(neighbour) == unit for neighbour in adjacency.get(member, {}))]
        linked_set = set(linked)
        groups.extend((unit, group) for group in _propagate_labels(adjacency, linked, max_iter))
        unlinked = sorted(member for member in members if member not in linked_set)
        if unlinked:
            groups.append((unit, unlinked))

    # 군집 id는 크기 내림차순 전역 번호 — 대시보드/인덱스의 cluster_N 규약 유지
    groups.sort(key=lambda entry: (-len(entry[1]), entry[0], entry[1][0]))
    clusters: Dict[str, List[str]] = {}
    with conn:
        conn.execute("DELETE FROM clusters;")
        for index, (unit, members) in enumerate(groups, start=1):
            cluster_id = f"cluster_{index}"
            clusters[cluster_id] = sorted(members)
            conn.execute("""
                INSERT INTO clusters (cluster_id, label, node_count, summary_md)
                VALUES (?, ?, ?, ?);
            """, (cluster_id, unit, len(members), f"{len(members)} nodes · 연구 단위 {unit}"))

    return clusters



def index_scaffold_database(conn: sqlite3.Connection, db_path: Optional[Path] = None) -> Dict[str, int]:
    """scaffold_internal.db의 18개 테이블 엔티티 및 상호 관계를 Live Neural Link에 색인.
    
    18개 테이블 순회:
    - entity:scaffold:material:{material_id}
    - entity:scaffold:protocol:{protocol_id}
    - entity:scaffold:cell_type:{cell_type_id}
    - entity:scaffold:drug:{drug_name}
    - entity:scaffold:optimization:{opt_id}
    - entity:scaffold:print_run:{run_id}
    - entity:scaffold:remodeling:{param_id}
    
    관계 엣지:
    - protocol -> material (has_material)
    - protocol -> cell_type (tested_with)
    - protocol -> drug (adsorbs)
    - print_run -> protocol (prints_protocol)
    - remodeling -> material (degradation_rate_of)
    - core files -> scaffold entities (implements / orchestrates / evaluates)
    - evidence -> scaffold entities (validates)
    """
    path = db_path or (REPO_ROOT / "knowledge" / "data" / "scaffold" / "scaffold_internal.db")
    if not path.exists():
        return {"nodes": 0, "edges": 0}

    s_conn = sqlite3.connect(str(path))
    s_conn.row_factory = sqlite3.Row
    nodes_count = 0
    edges_count = 0

    try:
        # 1. DB 자체 노드
        rel_db = str(path.relative_to(REPO_ROOT)) if REPO_ROOT in path.parents or path == REPO_ROOT else str(path)
        upsert_node(conn, node_id=f"file:{rel_db}", node_type=NODE_FILE, name=path.name, path=rel_db, grade=INTERNAL)
        nodes_count += 1

        # 2. Materials
        cur = s_conn.cursor()
        materials = cur.execute("SELECT material_id, base_name, variant FROM materials_master").fetchall()
        for m in materials:
            n_id = f"entity:scaffold:material:{m['material_id']}"
            display_name = f"{m['base_name']} ({m['variant']})" if m['variant'] else m['base_name']
            upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=display_name, grade=INTERNAL,
                        metadata={"base_name": m['base_name'], "variant": m['variant']})
            upsert_edge(conn, source_id=f"file:{rel_db}", target_id=n_id, relation="stores", weight=1.0)
            nodes_count += 1
            edges_count += 1

        # 3. Cell Types
        cell_types = cur.execute("SELECT cell_type_id, cell_name, tissue_origin FROM cell_types_master").fetchall()
        for c in cell_types:
            n_id = f"entity:scaffold:cell_type:{c['cell_type_id']}"
            upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=c['cell_name'], grade=INTERNAL,
                        metadata={"tissue": c['tissue_origin']})
            upsert_edge(conn, source_id=f"file:{rel_db}", target_id=n_id, relation="stores", weight=1.0)
            nodes_count += 1
            edges_count += 1

        # 4. Protocols
        protocols = cur.execute("SELECT protocol_id, material_id, conc_wt_percent FROM crosslinking_protocols").fetchall()
        for p in protocols:
            n_id = f"entity:scaffold:protocol:{p['protocol_id']}"
            upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=p['protocol_id'], grade=INTERNAL,
                        metadata={"conc_wt_percent": p['conc_wt_percent']})
            upsert_edge(conn, source_id=n_id, target_id=f"entity:scaffold:material:{p['material_id']}", relation="has_material", weight=1.2)
            upsert_edge(conn, source_id=f"file:{rel_db}", target_id=n_id, relation="stores", weight=1.0)
            nodes_count += 1
            edges_count += 2

        # 5. Biocompatibility (protocol <-> cell_type)
        bio = cur.execute("SELECT DISTINCT protocol_id, cell_type_id, viability_24h_percent FROM biocompatibility_results").fetchall()
        for b in bio:
            p_id = f"entity:scaffold:protocol:{b['protocol_id']}"
            c_id = f"entity:scaffold:cell_type:{b['cell_type_id']}"
            upsert_edge(conn, source_id=p_id, target_id=c_id, relation="tested_with", weight=0.9,
                        evidence_text=f"viability_24h={b['viability_24h_percent']}%")
            edges_count += 1

        # 6. Drug Adsorption (protocol <-> drug)
        drugs = cur.execute("SELECT DISTINCT protocol_id, drug_name FROM drug_adsorption").fetchall()
        seen_drugs = set()
        for d in drugs:
            drug_name = d['drug_name']
            drug_node = f"entity:scaffold:drug:{drug_name}"
            if drug_name not in seen_drugs:
                seen_drugs.add(drug_name)
                upsert_node(conn, node_id=drug_node, node_type=NODE_ENTITY, name=drug_name, grade=INTERNAL)
                nodes_count += 1
            upsert_edge(conn, source_id=f"entity:scaffold:protocol:{d['protocol_id']}", target_id=drug_node, relation="adsorbs", weight=0.8)
            edges_count += 1

        # 7. Print Runs
        runs = cur.execute("SELECT run_id, protocol_id, nozzle_gauge, measured_fidelity FROM print_runs").fetchall()
        for r in runs:
            n_id = f"entity:scaffold:print_run:{r['run_id']}"
            upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=r['run_id'], grade=INTERNAL,
                        metadata={"nozzle_gauge": r['nozzle_gauge'], "fidelity": r['measured_fidelity']})
            upsert_edge(conn, source_id=n_id, target_id=f"entity:scaffold:protocol:{r['protocol_id']}", relation="prints_protocol", weight=1.0)
            nodes_count += 1
            edges_count += 1

        # 8. Remodeling Params
        remods = cur.execute("SELECT param_id, material_id, k_deg_per_day FROM remodeling_params").fetchall()
        for rm in remods:
            n_id = f"entity:scaffold:remodeling:{rm['param_id']}"
            upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=rm['param_id'], grade=INTERNAL,
                        metadata={"k_deg": rm['k_deg_per_day']})
            upsert_edge(conn, source_id=n_id, target_id=f"entity:scaffold:material:{rm['material_id']}", relation="degradation_rate_of", weight=1.0)
            nodes_count += 1
            edges_count += 1

        # 9. Optimization Runs
        opts = cur.execute("SELECT opt_id, target_E_kpa, target_cell_type, suggested_protocol_id FROM optimization_runs").fetchall()
        for o in opts:
            n_id = f"entity:scaffold:optimization:{o['opt_id']}"
            upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=o['opt_id'], grade=INTERNAL,
                        metadata={"target_E": o['target_E_kpa']})
            nodes_count += 1
            if o['suggested_protocol_id']:
                target_p = f"entity:scaffold:protocol:{o['suggested_protocol_id']}"
                upsert_node(conn, node_id=target_p, node_type=NODE_ENTITY, name=o['suggested_protocol_id'], grade=INTERNAL)
                upsert_edge(conn, source_id=n_id, target_id=target_p, relation="suggested", weight=1.1)
                edges_count += 1

        # 10. 소스 코드 파일 링킹 (Core modules -> entities)
        core_files = [
            ("shared-services/libs/scaffold_twin/core/remodeling.py", "implements", "entity:scaffold:material:GELMA_80DoM"),
            ("shared-services/libs/scaffold_twin/core/printability.py", "implements", "entity:scaffold:material:GELMA_80DoM"),
            ("shared-services/libs/scaffold_twin/studio.py", "orchestrates", f"file:{rel_db}"),
            ("shared-services/libs/scaffold_twin/core/integrated_evaluator.py", "evaluates", f"file:{rel_db}"),
            ("shared-services/runners/run_scaffold_digital_twin.py", "executes", f"file:{rel_db}"),
        ]
        for c_path, rel_type, target in core_files:
            upsert_node(conn, node_id=f"file:{c_path}", node_type=NODE_FILE, name=Path(c_path).name, path=c_path, grade=INTERNAL)
            upsert_edge(conn, source_id=f"file:{c_path}", target_id=target, relation=rel_type, weight=1.5)
            edges_count += 1

        # 11. 증거 원장 링킹 (Evidence -> DB)
        evidence_keys = [
            ("EXP-SCAFFOLD-DIGITAL-TWIN-E2E", f"file:{rel_db}"),
            ("EXP-SCAFFOLD-TWIN-PHASE4-INGEST-20261014", f"file:{rel_db}"),
            ("EXP-SCAFFOLD-TWIN-PHASE5-INGEST-20261014", f"file:{rel_db}"),
            ("EXP-SCAFFOLD-TWIN-PHASE6-BO-UQ-20261014", f"file:{rel_db}"),
        ]
        for ev_key, target in evidence_keys:
            ev_id = f"evidence:{ev_key}"
            upsert_node(conn, node_id=ev_id, node_type=NODE_ENTITY, name=ev_key, grade=INTERNAL)
            upsert_edge(conn, source_id=ev_id, target_id=target, relation="validates", weight=1.5)
            edges_count += 1

    finally:
        s_conn.close()

    return {"nodes": nodes_count, "edges": edges_count}


def export_clusters_to_markdown(clusters: Dict[str, List[str]], out_dir: Optional[Path] = None,
                                labels: Optional[Dict[str, str]] = None) -> List[Path]:
    """군집 스냅샷 md 내보내기 (OMP 대시보드 및 관제용).

    labels: cluster_id → 연구 단위. 주어지면 각 군집 보고서에 단위를 함께 적는다.
    """
    dest = out_dir or COMMUNITIES_DIR
    dest.mkdir(parents=True, exist_ok=True)
    generated = []

    summary_file = dest / "COMMUNITIES_INDEX.md"
    lines = ["# 🌐 Live Neural Link — 지식 군집 스냅샷 (Communities)\n",
             f"- 최종 산출 일시: {datetime.datetime.now().isoformat()}\n",
             f"- 총 군집 수: {len(clusters)}\n\n",
             "| 군집 ID | 노드 수 | 대표 노드 요약 |\n",
             "|---|---|---|\n"]

    scaffold_cluster_id = None
    max_scaffold_nodes = 0

    for cid, members in clusters.items():
        c_file = dest / f"{cid}.md"
        preview = ", ".join(m.split(":")[-1] for m in members[:5])
        lines.append(f"| [[{cid}]] | {len(members)} | {preview}... |\n")

        # 스캐폴드 엔티티가 가장 많이 포함된 군집 감지
        scaffold_count = sum(1 for m in members if "scaffold" in m.lower())
        if scaffold_count > max_scaffold_nodes:
            max_scaffold_nodes = scaffold_count
            scaffold_cluster_id = cid

        # 개별 군집 md 작성
        unit = (labels or {}).get(cid)
        c_lines = [
            f"# 군집 보고서: {cid}\n\n",
            f"- 소속 노드 수: {len(members)}\n\n",
            *([f"- 연구 단위: {unit}\n\n"] if unit else []),
            "## 소속 노드 목록\n\n",
        ]
        for m in members:
            c_lines.append(f"- {m}\n")
        c_file.write_text("".join(c_lines), encoding="utf-8")
        generated.append(c_file)

    # cluster_scaffold_twin 정식 군집 전용 보고서 발행 (스캐폴드 군집 매핑)
    if scaffold_cluster_id:
        scaffold_members = clusters[scaffold_cluster_id]
        scaffold_cluster_file = dest / "cluster_scaffold_twin.md"
        s_lines = [
            "# 🧬 군집 보고서: cluster_scaffold_twin (3D Scaffold Digital Twin 전사 군집)\n\n",
            f"- 매핑 원본 군집: [[{scaffold_cluster_id}]]\n",
            f"- 소속 노드 수: {len(scaffold_members)}\n",
            f"- 스캐폴드 핵심 엔티티 수: {max_scaffold_nodes}\n\n",
            "## 핵심 아키텍처 및 소속 노드 목록\n\n",
        ]
        for m in scaffold_members:
            s_lines.append(f"- {m}\n")
        scaffold_cluster_file.write_text("".join(s_lines), encoding="utf-8")
        generated.append(scaffold_cluster_file)
        lines.append(f"\n> **✨ 특화 군집**: [[cluster_scaffold_twin]] ({len(scaffold_members)}개 노드, [[{scaffold_cluster_id}]] 매핑)\n")

    summary_file.write_text("".join(lines), encoding="utf-8")
    generated.append(summary_file)
    return generated


# ============================================================================
# §6 CellTx Twin + 공공 DB 카탈로그 통합 (WP7 — WO-FREEBUFF-CELLTX-BUILD-20261014-01)
# additive-only: 기존 함수·시그니처·동작 불변. 노드 네임스페이스 entity:celltx:*, entity:db:*.
# F2 교정: 공통 키(cell_type/construct_id/donor_id)가 실제로 존재하는 엣지만 생성.
# Tier U 자산 노드는 grade=CONFIDENTIAL 고정, 임베딩 대상에서 제외(Keeper가 등급으로 차단).
# ============================================================================

CELLTX_DEFAULT_DB = REPO_ROOT / "knowledge" / "data" / "celltx" / "celltx_internal.db"
CELLTX_CATALOG_DEFAULT = REPO_ROOT / "control" / "public-db-catalog.yaml"


def _celltx_rel(db_path: Path) -> str:
    try:
        return str(db_path.relative_to(REPO_ROOT))
    except ValueError:
        return str(db_path)


def index_celltx_database(conn: sqlite3.Connection,
                          db_path: Optional[Path] = None) -> Dict[str, int]:
    """celltx_internal.db 엔티티 및 실제 공통 키 관계를 Live Neural Link에 색인.

    노드: entity:celltx:{construct|cytokine|exhaustion|donor|run|param|asset}:<id>
    엣지: stores / uses_construct / from_donor / observed_for / shares_cell_context
    (scaffold cell_type 노드와 정규화 토큰 일치 시에만 — 키 없는 가상 링크 금지).
    DB 파일 부재 시 {"nodes": 0, "edges": 0} (sibling index_scaffold_database와 동일 계약).
    """
    path = Path(db_path) if db_path else CELLTX_DEFAULT_DB
    if not path.exists():
        return {"nodes": 0, "edges": 0}

    c_conn = sqlite3.connect(str(path))
    c_conn.row_factory = sqlite3.Row
    nodes_count = 0
    edges_count = 0
    created: Set[str] = set()

    def _add(n_id: str, name: str, grade: str,
             metadata: Optional[Dict[str, Any]] = None) -> None:
        nonlocal nodes_count
        upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=name,
                    grade=grade, metadata=metadata or {})
        created.add(n_id)
        nodes_count += 1

    def _link(src: str, dst: str, relation: str, weight: float = 1.0,
              evidence: str = "") -> None:
        nonlocal edges_count
        upsert_edge(conn, source_id=src, target_id=dst, relation=relation,
                    weight=weight, evidence_text=evidence)
        edges_count += 1

    try:
        rel_db = _celltx_rel(path)
        upsert_node(conn, node_id=f"file:{rel_db}", node_type=NODE_FILE,
                    name=path.name, path=rel_db, grade=INTERNAL)
        nodes_count += 1
        file_node = f"file:{rel_db}"
        cur = c_conn.cursor()

        def _rows(table: str, cols: str) -> List[sqlite3.Row]:
            try:
                return cur.execute(f"SELECT {cols} FROM {table}").fetchall()
            except sqlite3.Error:
                return []

        # 1. CAR constructs
        for r in _rows("car_constructs", "construct_id, cell_type, target, signaling, source_doi, confidence, origin"):
            n_id = f"entity:celltx:construct:{r['construct_id']}"
            _add(n_id, str(r['construct_id']), INTERNAL,
                 {"cell_type": r["cell_type"], "target": r["target"],
                  "signaling": r["signaling"], "source_doi": r["source_doi"],
                  "confidence": r["confidence"], "origin": r["origin"]})
            _link(file_node, n_id, "stores")

        # 2. cytokine_response
        for r in _rows("cytokine_response", "response_id, cell_type, cytokine, expansion_fold, viability_percent, source_doi, confidence, origin"):
            n_id = f"entity:celltx:cytokine:{r['response_id']}"
            _add(n_id, str(r['response_id']), INTERNAL,
                 {"cell_type": r["cell_type"], "cytokine": r["cytokine"],
                  "expansion_fold": r["expansion_fold"],
                  "viability_percent": r["viability_percent"],
                  "source_doi": r["source_doi"], "confidence": r["confidence"],
                  "origin": r["origin"]})
            _link(file_node, n_id, "stores")

        # 3. exhaustion_dynamics (+ construct 실키 엣지)
        for r in _rows("exhaustion_dynamics", "dyn_id, cell_type, construct_id, time_h, tim3_percent, source_doi, confidence, origin"):
            n_id = f"entity:celltx:exhaustion:{r['dyn_id']}"
            _add(n_id, str(r['dyn_id']), INTERNAL,
                 {"cell_type": r["cell_type"], "construct_id": r["construct_id"],
                  "time_h": r["time_h"], "tim3_percent": r["tim3_percent"],
                  "source_doi": r["source_doi"], "confidence": r["confidence"],
                  "origin": r["origin"]})
            _link(file_node, n_id, "stores")
            if r["construct_id"]:
                tgt = f"entity:celltx:construct:{r['construct_id']}"
                if tgt in created:
                    _link(n_id, tgt, "observed_for", weight=1.0,
                          evidence=f"construct_id={r['construct_id']}")

        # 4. donor_variability
        for r in _rows("donor_variability", "donor_id, cell_type, age, cmv_status, kir_haplotype, source_doi, confidence, origin"):
            n_id = f"entity:celltx:donor:{r['donor_id']}"
            _add(n_id, str(r['donor_id']), INTERNAL,
                 {"cell_type": r["cell_type"], "age": r["age"],
                  "cmv_status": r["cmv_status"], "kir_haplotype": r["kir_haplotype"],
                  "source_doi": r["source_doi"], "confidence": r["confidence"],
                  "origin": r["origin"]})
            _link(file_node, n_id, "stores")

        # 5. manufacturing_runs (+ construct/donor 실키 엣지)
        for r in _rows("manufacturing_runs", "lot_id, cell_type, construct_id, donor_id, expansion_fold, vcn, source_doi, confidence, origin"):
            n_id = f"entity:celltx:run:{r['lot_id']}"
            _add(n_id, str(r['lot_id']), INTERNAL,
                 {"cell_type": r["cell_type"], "construct_id": r["construct_id"],
                  "donor_id": r["donor_id"], "expansion_fold": r["expansion_fold"],
                  "vcn": r["vcn"], "source_doi": r["source_doi"],
                  "confidence": r["confidence"], "origin": r["origin"]})
            _link(file_node, n_id, "stores")
            if r["construct_id"]:
                tgt = f"entity:celltx:construct:{r['construct_id']}"
                if tgt in created:
                    _link(n_id, tgt, "uses_construct", weight=1.1,
                          evidence=f"construct_id={r['construct_id']}")
            if r["donor_id"]:
                tgt = f"entity:celltx:donor:{r['donor_id']}"
                if tgt in created:
                    _link(n_id, tgt, "from_donor", weight=1.1,
                          evidence=f"donor_id={r['donor_id']}")

        # 6. model_parameters
        for r in _rows("model_parameters", "param_id, name, value, unit, source_doi, status, confidence"):
            n_id = f"entity:celltx:param:{r['param_id']}"
            _add(n_id, str(r["name"] or r["param_id"]), INTERNAL,
                 {"param_id": r["param_id"], "value": r["value"], "unit": r["unit"],
                  "source_doi": r["source_doi"], "status": r["status"],
                  "confidence": r["confidence"]})
            _link(file_node, n_id, "stores")

        # 7. Tier U 자산 — grade=CONFIDENTIAL 고정, 메타 최소 (경로·해시·계약 미포함)
        for r in _rows("user_data_assets", "asset_id, owner, category, status"):
            n_id = f"entity:celltx:asset:{r['asset_id']}"
            _add(n_id, str(r['asset_id']), CONFIDENTIAL,
                 {"owner": r["owner"], "category": r["category"],
                  "status": r["status"]})
            _link(file_node, n_id, "stores")

        # 8. scaffold 교차 엣지 — 정규화 cell_type 토큰이 실제 양쪽에 존재할 때만
        cur_reg = conn.cursor()
        try:
            scaf_nodes = cur_reg.execute(
                "SELECT node_id, name FROM nodes WHERE node_id LIKE 'entity:scaffold:cell_type:%'"
            ).fetchall()
        except sqlite3.Error:
            scaf_nodes = []
        seen_tokens: Set[str] = set()
        for table, idcol in (("car_constructs", "construct_id"), ("cytokine_response", "response_id"),
                             ("manufacturing_runs", "lot_id"), ("donor_variability", "donor_id")):
            kind = {"car_constructs": "construct", "cytokine_response": "cytokine",
                    "manufacturing_runs": "run", "donor_variability": "donor"}[table]
            for r in _rows(table, f"{idcol}, cell_type"):
                tok = str(r["cell_type"] or "").strip().upper()
                if not tok or tok in seen_tokens:
                    continue
                seen_tokens.add(tok)
                src = f"entity:celltx:{kind}:{r[idcol]}"
                for sn_id, sn_name in scaf_nodes:
                    hay = f"{sn_id} {sn_name}".upper()
                    if tok in hay or any(t == tok for t in hay.replace("-", " ").split()):
                        _link(src, sn_id, "shares_cell_context", weight=0.6,
                              evidence=f"cell_type={r['cell_type']}")
    finally:
        c_conn.close()

    return {"nodes": nodes_count, "edges": edges_count}


def index_public_db_catalog(conn: sqlite3.Connection,
                            catalog_path: Optional[Path] = None) -> Dict[str, int]:
    """공공 DB 카탈로그를 entity:db:<id> 노드로 색인 (행 값이 아닌 'DB가 무엇을 아는가').

    등급: tier U → CONFIDENTIAL, tier D 또는 access login/manual → INTERNAL, 나머지 PUBLIC.
    카탈로그 파일 부재 시 {"nodes": 0, "edges": 0}. 스키마 위반 시 ValueError (fail-closed).
    """
    try:
        from drylab_dblake.catalog import load_catalog
    except ImportError as e:
        raise RuntimeError(f"drylab_dblake.catalog required for catalog indexing: {e}")
    path = Path(catalog_path) if catalog_path else CELLTX_CATALOG_DEFAULT
    if not path.exists():
        return {"nodes": 0, "edges": 0}

    entries, report = load_catalog(path)
    if not report.get("ok"):
        raise ValueError(f"public-db catalog invalid: {report.get('errors', [])[:5]}")

    try:
        rel = str(path.relative_to(REPO_ROOT))
    except ValueError:
        rel = str(path)
    upsert_node(conn, node_id=f"file:{rel}", node_type=NODE_FILE,
                name=path.name, path=rel, grade=INTERNAL)
    nodes_count, edges_count = 1, 0
    for e in entries:
        tier = str(e.get("tier", ""))
        access = str(e.get("access", ""))
        grade = CONFIDENTIAL if tier == "U" else (
            INTERNAL if (tier == "D" or access in ("login", "manual")) else PUBLIC)
        n_id = f"entity:db:{e.get('id')}"
        upsert_node(conn, node_id=n_id, node_type=NODE_ENTITY, name=str(e.get("name", e.get("id"))),
                    grade=grade,
                    metadata={"tier": tier, "access": access,
                              "license": e.get("license"), "adapter": e.get("adapter"),
                              "linked_keys": e.get("linked_keys"),
                              "est_size_gb": e.get("est_size_gb"),
                              "measured_size_gb": e.get("measured_size_gb"),
                              "status": e.get("status")})
        nodes_count += 1
        upsert_edge(conn, source_id=f"file:{rel}", target_id=n_id,
                    relation="stores", weight=1.0)
        edges_count += 1
    return {"nodes": nodes_count, "edges": edges_count}


def cluster_celltx_twin(conn: sqlite3.Connection,
                        out_dir: Optional[Path] = None) -> Dict[str, Any]:
    """LPA 군집 후 celltx 지배 군집을 cluster_celltx_twin.md로 발행 + 인덱스 1행 추가.

    COMMUNITIES_INDEX.md는 append-only (기존 행 불변, 마커 중복 방지).
    """
    clusters = compute_label_propagation_clusters(conn)
    best_cid, best_members, best_n = None, [], 0
    for cid, members in clusters.items():
        n = sum(1 for m in members if "celltx" in m)
        if n > best_n:
            best_cid, best_members, best_n = cid, members, n
    if best_cid is None:
        return {"cluster_file": None, "members": 0, "mapped_from": None}
    dest = Path(out_dir) if out_dir else COMMUNITIES_DIR
    dest.mkdir(parents=True, exist_ok=True)
    c_file = dest / "cluster_celltx_twin.md"
    c_file.write_text("".join([
        "# 🧬 군집 보고서: cluster_celltx_twin (CellTx Digital Twin + 공공 DB 레이크 전사 군집)\n\n",
        f"- 매핑 원본 군집: [[{best_cid}]]\n",
        f"- 소속 노드 수: {len(best_members)}\n",
        f"- CellTx 핵심 엔티티 수: {best_n}\n\n",
        "## 핵심 아키텍처 및 소속 노드 목록\n\n",
        *[f"- {m}\n" for m in best_members],
    ]), encoding="utf-8")
    index_file = dest / "COMMUNITIES_INDEX.md"
    marker = f"cluster_celltx_twin::{best_cid}"
    if not index_file.exists():
        index_file.write_text("# 🌐 Live Neural Link — 지식 군집 스냅샷 (Communities)\n\n", encoding="utf-8")
    existing = index_file.read_text(encoding="utf-8")
    if marker not in existing:
        with open(index_file, "a", encoding="utf-8") as fh:
            fh.write(f"\n> **✨ 특화 군집**: [[cluster_celltx_twin]] "
                     f"({len(best_members)}개 노드, [[{best_cid}]] 매핑) <!-- {marker} -->\n")
    return {"cluster_file": str(c_file), "members": len(best_members),
            "celltx_nodes": best_n, "mapped_from": best_cid}


# ============================================================================
# §7 workspace Data-Plane & Real Omics Integration (Inter-OS Live Bridge)
# ============================================================================

LEGACY_WORKSPACE_ROOT = Path(os.environ.get("LEGACY_WORKSPACE_ROOT", str(DRYLAB_WORKSPACE_ROOT / "workspace")))
WORKSPACE_DATA_PLANE_DEFAULT = LEGACY_WORKSPACE_ROOT / "20-Knowledge-Plane" / "data-plane"


def index_berkana_data_plane(conn: sqlite3.Connection,
                             data_plane_dir: Optional[Path] = None) -> Dict[str, int]:
    """workspace 20-Knowledge-Plane/data-plane 실데이터 자산을 Live Neural Link에 색인.

    단일 진실 소스 연동:
    - PROJECT_RNASeq (CRISP-SS-001 Pangasianodon hypophthalmus 실측 전사체 데이터셋)
      - raw_data: 12개 FASTQ (PE150, 406.8M reads)
      - alignments: 6개 sorted BAM/BAI (STAR 2.7.11b 정렬, 90.26% 고유 매핑, 7.38% 미매핑)
      - counts: 29,226개 유전자 발현 정량 매트릭스
      - downstream_results: DESeq2 차등발현 및 마커 분석 결과
      - ref_genome: GCF_027358585.1_fPanHyp1.pri 어셈블리
    - 기타 데이터셋: BioNexus_FASTQ_Bovine, BioNexus_Ohmics_Data, DATASET, HUMANATLAS_DATASET 등

    관계 엣지:
    - dataset -> profiles_cell_line -> entity:cell_line:CRISP-SS-001
    - dataset -> host_organism -> entity:organism:pangasianodon_hypophthalmus
    - entity:cell_line:CRISP-SS-001 -> has_transcriptome_data -> dataset
    - dataset -> contains_file -> 각 파일 노드
    - counts -> expression_quantification -> dataset
    - deseq2 -> differential_expression -> dataset
    - regulatory docs -> primary_wetlab_evidence -> dataset
    """
    path = Path(data_plane_dir) if data_plane_dir else WORKSPACE_DATA_PLANE_DEFAULT
    if not path.exists():
        return {"nodes": 0, "edges": 0}

    nodes_count = 0
    edges_count = 0

    def _add(n_id: str, n_type: str, name: str, grade: str,
             path_val: Optional[str] = None, sha256_val: Optional[str] = None,
             mtime_val: Optional[float] = None, status_val: Optional[str] = None,
             metadata: Optional[Dict[str, Any]] = None) -> None:
        nonlocal nodes_count
        upsert_node(conn, node_id=n_id, node_type=n_type, name=name,
                    grade=grade, path=path_val, sha256=sha256_val,
                    mtime=mtime_val, status=status_val, metadata=metadata or {})
        nodes_count += 1

    def _link(src: str, dst: str, relation: str, weight: float = 1.0,
              evidence: str = "") -> None:
        nonlocal edges_count
        upsert_edge(conn, source_id=src, target_id=dst, relation=relation,
                    weight=weight, evidence_text=evidence)
        edges_count += 1

    # 1. 생물학적/규제 핵심 엔티티 노드 보장
    cell_line_node = "entity:cell_line:CRISP-SS-001"
    _add(cell_line_node, NODE_ENTITY, "CRISP-SS-001 (DG-ADSC Pangasianodon hypophthalmus cell line)",
         INTERNAL, metadata={"species": "Pangasianodon hypophthalmus", "lineage": "Adipose-derived stem cell"})

    organism_node = "entity:organism:pangasianodon_hypophthalmus"
    _add(organism_node, NODE_ENTITY, "Pangasianodon hypophthalmus (Striped Catfish)",
         PUBLIC, metadata={"ncbi_taxid": 7998, "common_name": "Striped catfish / Patin"})

    tech_rnaseq_node = "entity:technology:rna_seq"
    _add(tech_rnaseq_node, NODE_ENTITY, "RNA-Seq (Bulk Transcriptome Sequencing)",
         PUBLIC, metadata={"platform": "Illumina NovaSeq 6000", "read_type": "PE150"})

    # 2. PROJECT_RNASeq 전사체 실데이터셋 색인
    rnaseq_dir = path / "PROJECT_RNASeq"
    if rnaseq_dir.exists():
        ds_id = "entity:dataset:PROJECT_RNASeq"
        _add(ds_id, NODE_ENTITY, "PROJECT_RNASeq", INTERNAL,
             path_val=str(rnaseq_dir),
             metadata={
                 "title": "Danagreen Adipose-Derived Stem Cell (DG-ADSC / CRISP-SS-001) RNA-seq Dataset",
                 "project_id": "PROJECT",
                 "samples": ["2D-WC_B2_a", "2D-WC_B2_b", "2D-WC_B2_c", "2D-post_a", "2D-post_b", "2D-post_c"],
                 "conditions": {"DG-Pre": "2D-WC_B2 (3 replicates)", "DG-Post": "2D-post (3 replicates)"},
                 "ref_genome": "GCF_027358585.1_fPanHyp1.pri",
                 "alignment_tool": "STAR 2.7.11b",
                 "unique_mapping_rate": "90.26%",
                 "unmapped_rate": "7.38%",
                 "quantified_genes": 29226,
                 "total_reads": 406852200,
                 "raw_size_gb": 36.6,
                 "alignments_size_gb": 22.5,
                 "data_status": "AUTHENTIC_RESTORED_CLEAN",
             })

        _link(ds_id, cell_line_node, "profiles_cell_line", weight=2.0, evidence="Primary wetlab RNA-seq for CRISP-SS-001")
        _link(cell_line_node, ds_id, "has_transcriptome_data", weight=2.0)
        _link(ds_id, organism_node, "host_organism", weight=2.0)
        _link(ds_id, tech_rnaseq_node, "uses_technology", weight=1.5)

        # A. Counts table
        counts_file = rnaseq_dir / "counts" / "PROJECT_gene_counts.txt"
        if counts_file.exists():
            c_id = f"file:berkana:data-plane/PROJECT_RNASeq/counts/{counts_file.name}"
            _add(c_id, NODE_FILE, counts_file.name, INTERNAL, path_val=str(counts_file),
                 mtime_val=counts_file.stat().st_mtime,
                 metadata={"genes_count": 29226, "samples_count": 6, "format": "featureCounts matrix"})
            _link(ds_id, c_id, "contains_file")
            _link(c_id, ds_id, "expression_quantification", weight=1.8, evidence="29,226 genes raw count matrix across 6 samples")

        # B. DESeq2 downstream results
        deseq_file = rnaseq_dir / "downstream_results" / "DESeq2_Frozen_vs_2D_Cells.csv"
        if deseq_file.exists():
            d_id = f"file:berkana:data-plane/PROJECT_RNASeq/downstream_results/{deseq_file.name}"
            _add(d_id, NODE_FILE, deseq_file.name, INTERNAL, path_val=str(deseq_file),
                 mtime_val=deseq_file.stat().st_mtime,
                 metadata={"comparison": "Frozen vs 2D Cultured Cells", "analysis": "DESeq2 differential expression"})
            _link(ds_id, d_id, "contains_file")
            _link(d_id, ds_id, "differential_expression", weight=1.8, evidence="DESeq2 differential expression log2FC, pvalue, padj")

        # C. Alignments (6 sorted BAM files)
        align_dir = rnaseq_dir / "alignments"
        if align_dir.exists():
            for bam in sorted(align_dir.glob("*.Aligned.sortedByCoord.out.bam")):
                b_id = f"file:berkana:data-plane/PROJECT_RNASeq/alignments/{bam.name}"
                bai = bam.with_suffix(".bam.bai")
                _add(b_id, NODE_FILE, bam.name, INTERNAL, path_val=str(bam),
                     mtime_val=bam.stat().st_mtime,
                     metadata={"indexed": bai.exists(), "aligner": "STAR 2.7.11b", "format": "BAM coordinate sorted"})
                _link(ds_id, b_id, "contains_alignment", weight=1.2)

        # D. Raw FASTQ (12 files)
        raw_dir = rnaseq_dir / "raw_data"
        if raw_dir.exists():
            for fq in sorted(raw_dir.glob("*.fastq.gz")):
                fq_id = f"file:berkana:data-plane/PROJECT_RNASeq/raw_data/{fq.name}"
                _add(fq_id, NODE_FILE, fq.name, INTERNAL, path_val=str(fq),
                     mtime_val=fq.stat().st_mtime,
                     metadata={"format": "FASTQ gzip", "sequencer": "NovaSeq 6000"})
                _link(ds_id, fq_id, "contains_raw_fastq", weight=1.0)

        # E. Reference Genome
        ref_fna = rnaseq_dir / "ref_genome" / "GCF_027358585.1_fPanHyp1.pri_genomic.fna"
        if ref_fna.exists():
            ref_id = f"file:berkana:data-plane/PROJECT_RNASeq/ref_genome/{ref_fna.name}"
            _add(ref_id, NODE_FILE, ref_fna.name, PUBLIC, path_val=str(ref_fna),
                 metadata={"assembly": "GCF_027358585.1_fPanHyp1.pri", "organism": "Pangasianodon hypophthalmus"})
            _link(ds_id, ref_id, "aligned_against_reference", weight=1.5)

        # F. Empirical AMR Evidence & Regulatory Cross-Linking
        evidence_files = [
            "evidence/CARD-AMR-REALPROTEOME-20261017-RUN/EXP-CARD-AMR-REALPROTEOME-20261017.json",
            "evidence/CARD-AMR-EXPRESSION-CROSSREF-20261017-RUN/EXP-CARD-AMR-EXPRESSION-CROSSREF-20261017.json",
            "evidence/CARD-AMR-TRACKB-REALREADS-20261017-RUN/EXP-CARD-AMR-TRACKB-REALREADS-20261017.json",
            "evidence/CARD-AMR-TRACKB-REALREADS-20261017-RUN/salvaged_reads.fasta",
            "evidence/CARD-AMR-SCREENING-MATRIX-DG-PRE-POST-v2.1.csv",
            "evidence/EXP-DATA-INTEGRITY-INCIDENT-PROJECT-20261017.json",
        ]
        for ev_rel in evidence_files:
            ev_path = REPO_ROOT / ev_rel
            if ev_path.exists():
                ev_node = f"file:{ev_rel}"
                _add(ev_node, NODE_FILE, ev_path.name, INTERNAL, path_val=ev_rel,
                     mtime_val=ev_path.stat().st_mtime)
                _link(ev_node, ds_id, "empirical_evidence_for", weight=2.0,
                      evidence="Empirical evidence artifact derived from or profiling PROJECT dataset")
                _link(ds_id, ev_node, "has_empirical_evidence", weight=2.0)

        reg_docs = [
            "papers/reviewed/RESPONSE-TO-SFA-RFI-DANAGREEN-20261016-KO.md",
            "papers/reviewed/RESPONSE-TO-SFA-RFI-DANAGREEN-20261016-EN.md",
            "papers/reviewed/DOSSIER-V1.8-INSERTION-PACKAGE.md",
            "papers/reviewed/REPORT-INSILICO-CARD-AMR-SAFETY-ASSESSMENT-20261016-KO.md",
            "papers/reviewed/REPORT-INSILICO-CARD-AMR-SAFETY-ASSESSMENT-20261016-EN.md",
        ]
        for doc_rel in reg_docs:
            doc_path = REPO_ROOT / doc_rel
            if doc_path.exists():
                doc_node = f"file:{doc_rel}"
                _add(doc_node, NODE_FILE, doc_path.name, INTERNAL, path_val=doc_rel)
                _link(doc_node, ds_id, "primary_wetlab_evidence", weight=2.0,
                      evidence="RNA-seq empirical dataset referenced in regulatory submission")

    # 3. 기타 workspace data-plane 데이터셋 순회 등록
    for sub in sorted(path.iterdir()):
        if not sub.is_dir() or sub.name in ("PROJECT_RNASeq", "memory", "models"):
            continue
        sub_ds_id = f"entity:dataset:{sub.name}"
        _add(sub_ds_id, NODE_ENTITY, sub.name, INTERNAL, path_val=str(sub),
             metadata={"name": sub.name, "category": "berkana_data_plane"})
        for item in sorted(sub.glob("*")):
            if item.is_file() and not item.name.startswith("."):
                f_id = f"file:berkana:data-plane/{sub.name}/{item.name}"
                _add(f_id, NODE_FILE, item.name, INTERNAL, path_val=str(item),
                     metadata={"dataset": sub.name})
                _link(sub_ds_id, f_id, "contains_file", weight=1.0)

    return {"nodes": nodes_count, "edges": edges_count}


# ============================================================================
# §8 CIH_OfficeOS Integration (Corporate Intelligence & Hostile Defense)
# ============================================================================

CIH_ROOT_DEFAULT = Path(os.environ.get("CIH_ROOT", str(DRYLAB_WORKSPACE_ROOT / "CIH_OfficeOS")))


def index_cih_officeos(conn: sqlite3.Connection,
                       cih_root: Optional[Path] = None) -> Dict[str, int]:
    """CIH_OfficeOS 자산(Deals, Valuation, Consulting, Su-tak, Regulatory)을 Live Neural Link에 색인.

    단일 진실 소스 연동:
    - Root Entity: entity:os:cih_officeos
    - Subsystem: entity:cih:corporate_hunting_hq
      - Deals: entity:deal:{deal_name} -> contains_file -> file:cih:sessions/corporate_hunting_hq/exports/deals/...
        - Valuation reports, Pitch decks, SPA drafts, Bento cards, manifests
      - Consulting: entity:cih:consulting
    - Subsystem: entity:cih:office_hq
      - Regulatory: entity:cih:regulatory_pack:{pack_name}
      - Su-tak: entity:cih:sutak_pack:{pack_name}
        - Cross-linking: transfers_cell_line -> entity:cell_line:CRISP-SS-001
      - Reports: entity:cih:reports
    - Approvals: entity:cih:approvals
    """
    path = Path(cih_root) if cih_root else CIH_ROOT_DEFAULT
    if not path.exists():
        return {"nodes": 0, "edges": 0}

    nodes_count = 0
    edges_count = 0

    def _add(n_id: str, n_type: str, name: str, grade: str,
             path_val: Optional[str] = None, sha256_val: Optional[str] = None,
             mtime_val: Optional[float] = None, status_val: Optional[str] = None,
             metadata: Optional[Dict[str, Any]] = None) -> None:
        nonlocal nodes_count
        upsert_node(conn, node_id=n_id, node_type=n_type, name=name,
                    grade=grade, path=path_val, sha256=sha256_val,
                    mtime=mtime_val, status=status_val, metadata=metadata or {})
        nodes_count += 1

    def _link(src: str, dst: str, relation: str, weight: float = 1.0,
              evidence: str = "") -> None:
        nonlocal edges_count
        upsert_edge(conn, source_id=src, target_id=dst, relation=relation,
                    weight=weight, evidence_text=evidence)
        edges_count += 1

    # 1. CIH_OfficeOS OS 루트 엔티티 노드 보장
    cih_os_node = "entity:os:cih_officeos"
    _add(cih_os_node, NODE_ENTITY, "CIH_OfficeOS (Corporate Intelligence & Hostile Defense Office OS)",
         INTERNAL, path_val=str(path),
         metadata={"role": "M&A, Valuation, Su-tak, Bio-Regulatory", "governance": "Approval-Gate Mandate"})

    # 생물학적 핵심 엔티티 노드 보장
    cell_line_node = "entity:cell_line:CRISP-SS-001"
    _add(cell_line_node, NODE_ENTITY, "CRISP-SS-001 (DG-ADSC Pangasianodon hypophthalmus cell line)",
         INTERNAL, metadata={"species": "Pangasianodon hypophthalmus", "lineage": "Adipose-derived stem cell"})

    # 2. Corporate Hunting HQ 색인
    corp_hq_node = "entity:cih:corporate_hunting_hq"
    _add(corp_hq_node, NODE_ENTITY, "Corporate Hunting HQ (M&A, Raider Defense & Quantitative Valuation)",
         INTERNAL, path_val=str(path / "sessions" / "corporate_hunting_hq"),
         metadata={"lead_agent": "Gordon", "financial_agent": "Vance"})
    _link(cih_os_node, corp_hq_node, "has_subsystem", weight=2.0)

    # 2-A. Deals 색인
    deals_dir = path / "sessions" / "corporate_hunting_hq" / "exports" / "deals"
    if deals_dir.exists():
        for d in sorted(deals_dir.iterdir()):
            if not d.is_dir() or d.name.startswith("."):
                continue
            deal_node = f"entity:deal:{d.name}"
            _add(deal_node, NODE_ENTITY, f"Deal: {d.name}", INTERNAL, path_val=str(d),
                 metadata={"deal_name": d.name, "category": "corporate_deal"})
            _link(corp_hq_node, deal_node, "manages_deal", weight=1.8)

            for item in sorted(d.rglob("*")):
                if not item.is_file() or item.name.startswith("."):
                    continue
                rel_p = f"cih:{item.relative_to(path)}"
                f_id = f"file:{rel_p}"
                mtime = item.stat().st_mtime
                raw_bytes = item.read_bytes()
                sha256 = hashlib.sha256(raw_bytes).hexdigest()
                grade = classify_document(str(item))

                _add(f_id, NODE_FILE, item.name, grade, path_val=str(item),
                     sha256_val=sha256, mtime_val=mtime,
                     metadata={"deal": d.name, "rel_path": str(item.relative_to(d))})
                _link(deal_node, f_id, "contains_file", weight=1.2)

                if "manifest" in item.name.lower():
                    _link(f_id, deal_node, "manifest_of", weight=2.0, evidence="Deal manifest metadata")
                elif "valuation" in str(item).lower() or item.name.startswith(("dcf_", "lbo_", "merger_")):
                    _link(f_id, deal_node, "valuation_for", weight=1.8, evidence="Financial engineering & valuation report")
                elif "contract" in str(item).lower() or "spa" in item.name.lower() or "poison_pill" in item.name.lower():
                    _link(f_id, deal_node, "legal_defense_for", weight=1.8, evidence="M&A contract & hostile defense dossier")
                elif item.suffix.lower() in (".pptx", ".xml") or "slide" in item.name.lower():
                    _link(f_id, deal_node, "pitch_deck_for", weight=1.5, evidence="Board presentation pitch deck")

    # 2-B. Consulting 색인
    consult_dir = path / "sessions" / "corporate_hunting_hq" / "exports" / "consulting"
    if consult_dir.exists():
        consult_node = "entity:cih:consulting"
        _add(consult_node, NODE_ENTITY, "Corporate Strategic Consulting", INTERNAL, path_val=str(consult_dir),
             metadata={"lead_agent": "McKinsey"})
        _link(corp_hq_node, consult_node, "manages_consulting", weight=1.5)
        for item in sorted(consult_dir.rglob("*")):
            if item.is_file() and not item.name.startswith("."):
                rel_p = f"cih:{item.relative_to(path)}"
                f_id = f"file:{rel_p}"
                sha256 = hashlib.sha256(item.read_bytes()).hexdigest()
                _add(f_id, NODE_FILE, item.name, INTERNAL, path_val=str(item),
                     sha256_val=sha256, mtime_val=item.stat().st_mtime)
                _link(consult_node, f_id, "contains_file", weight=1.2)

    # 3. Office HQ 색인
    office_hq_node = "entity:cih:office_hq"
    _add(office_hq_node, NODE_ENTITY, "Office HQ (Su-tak, Regulatory, Decks & Administrative Hub)",
         INTERNAL, path_val=str(path / "sessions" / "office_hq"),
         metadata={"lead_agent": "Regulatory Lead"})
    _link(cih_os_node, office_hq_node, "has_subsystem", weight=2.0)

    # 3-A. Regulatory Packs 색인
    reg_dir = path / "sessions" / "office_hq" / "exports" / "regulatory"
    if reg_dir.exists():
        for r_item in sorted(reg_dir.iterdir()):
            if r_item.is_dir() and not r_item.name.startswith("."):
                reg_pack_node = f"entity:cih:regulatory_pack:{r_item.name}"
                _add(reg_pack_node, NODE_ENTITY, f"Regulatory Pack: {r_item.name}", INTERNAL, path_val=str(r_item),
                     metadata={"dossier": r_item.name})
                _link(office_hq_node, reg_pack_node, "manages_dossier", weight=1.8)
                _link(reg_pack_node, cell_line_node, "regulatory_evaluation_of", weight=2.0,
                      evidence="Food ingredient / temporary standard dossier for DG-ADSC cell line")
                for f in sorted(r_item.rglob("*")):
                    if f.is_file() and not f.name.startswith("."):
                        rel_p = f"cih:{f.relative_to(path)}"
                        f_id = f"file:{rel_p}"
                        sha256 = hashlib.sha256(f.read_bytes()).hexdigest()
                        _add(f_id, NODE_FILE, f.name, INTERNAL, path_val=str(f),
                             sha256_val=sha256, mtime_val=f.stat().st_mtime)
                        _link(reg_pack_node, f_id, "contains_file", weight=1.2)

    # 3-B. Su-tak Packs 색인
    sutak_dir = path / "sessions" / "office_hq" / "exports" / "su_tak"
    if sutak_dir.exists():
        for s_item in sorted(sutak_dir.iterdir()):
            if s_item.is_dir() and not s_item.name.startswith("."):
                sutak_pack_node = f"entity:cih:sutak_pack:{s_item.name}"
                _add(sutak_pack_node, NODE_ENTITY, f"Su-tak Pack: {s_item.name}", INTERNAL, path_val=str(s_item),
                     metadata={"su_tak": s_item.name})
                _link(office_hq_node, sutak_pack_node, "manages_sutak", weight=1.8)
                _link(sutak_pack_node, cell_line_node, "transfers_cell_line", weight=2.0,
                      evidence="GBTP Andong animal cell validation center WCB tech transfer")
                for f in sorted(s_item.rglob("*")):
                    if f.is_file() and not f.name.startswith("."):
                        rel_p = f"cih:{f.relative_to(path)}"
                        f_id = f"file:{rel_p}"
                        sha256 = hashlib.sha256(f.read_bytes()).hexdigest()
                        _add(f_id, NODE_FILE, f.name, INTERNAL, path_val=str(f),
                             sha256_val=sha256, mtime_val=f.stat().st_mtime)
                        _link(sutak_pack_node, f_id, "contains_file", weight=1.2)
                        if "manifest" in f.name.lower():
                            _link(f_id, sutak_pack_node, "manifest_of", weight=2.0)

    # 3-C. Reports 색인
    reports_dir = path / "sessions" / "office_hq" / "exports" / "reports"
    if reports_dir.exists():
        for f in sorted(reports_dir.iterdir()):
            if f.is_file() and not f.name.startswith("."):
                rel_p = f"cih:{f.relative_to(path)}"
                f_id = f"file:{rel_p}"
                sha256 = hashlib.sha256(f.read_bytes()).hexdigest()
                _add(f_id, NODE_FILE, f.name, INTERNAL, path_val=str(f),
                     sha256_val=sha256, mtime_val=f.stat().st_mtime)
                _link(office_hq_node, f_id, "contains_report", weight=1.2)

    # 4. Approvals 색인 (사령관 결재 대장)
    approvals_dir = path / "sessions" / "approvals"
    if approvals_dir.exists():
        for f in sorted(approvals_dir.iterdir()):
            if f.is_file() and f.suffix == ".json" and not f.name.startswith("."):
                rel_p = f"cih:{f.relative_to(path)}"
                f_id = f"file:{rel_p}"
                sha256 = hashlib.sha256(f.read_bytes()).hexdigest()
                _add(f_id, NODE_FILE, f.name, INTERNAL, path_val=str(f),
                     sha256_val=sha256, mtime_val=f.stat().st_mtime,
                     metadata={"category": "approval_ledger"})
                _link(cih_os_node, f_id, "has_approval_ledger", weight=2.0,
                      evidence="Supreme Commander Approval-Gate Ledger")

    return {"nodes": nodes_count, "edges": edges_count}


# ============================================================================
# §9 Unified Workspace Integration (Multi-OS Hub & Relocation Engine)
# ============================================================================

WORKSPACE_ROOT_DEFAULT = Path(os.environ.get("WORKSPACE_ROOT", str(DRYLAB_WORKSPACE_ROOT / "unified-workspace")))


def index_unified_workspace(conn: sqlite3.Connection,
                            ws_root: Optional[Path] = None) -> Dict[str, int]:
    """Unified Workspace 자산(Projects, Ledgers, Outputs, Staging)을 Live Neural Link에 색인.

    단일 진실 소스 연동:
    - Root Entity: entity:os:unified_workspace
    - Projects: entity:workspace:project:{project_id}
      - Ledger: file:workspace:projects/{project_id}/ledger.json -> has_ledger
      - Outputs: entity:workspace:output:{project_id}:{output_id}
        - Cross-linking: relocated_to -> target OS file node (workspace / DryLab / CIH_OfficeOS)
    - Staging: file:workspace:staging/{filename}
    - Cross-OS Hub edges:
      - entity:os:unified_workspace -> bridges_os -> entity:os:cih_officeos
      - entity:os:unified_workspace -> bridges_os -> entity:dataset:PROJECT_RNASeq
    """
    path = Path(ws_root) if ws_root else WORKSPACE_ROOT_DEFAULT
    if not path.exists():
        return {"nodes": 0, "edges": 0}

    nodes_count = 0
    edges_count = 0

    def _add(n_id: str, n_type: str, name: str, grade: str,
             path_val: Optional[str] = None, sha256_val: Optional[str] = None,
             mtime_val: Optional[float] = None, status_val: Optional[str] = None,
             metadata: Optional[Dict[str, Any]] = None) -> None:
        nonlocal nodes_count
        upsert_node(conn, node_id=n_id, node_type=n_type, name=name,
                    grade=grade, path=path_val, sha256=sha256_val,
                    mtime=mtime_val, status=status_val, metadata=metadata or {})
        nodes_count += 1

    def _link(src: str, dst: str, relation: str, weight: float = 1.0,
              evidence: str = "") -> None:
        nonlocal edges_count
        upsert_edge(conn, source_id=src, target_id=dst, relation=relation,
                    weight=weight, evidence_text=evidence)
        edges_count += 1

    # 1. Unified Workspace OS 허브 엔티티 노드 보장
    ws_os_node = "entity:os:unified_workspace"
    _add(ws_os_node, NODE_ENTITY, "Unified Workspace (Multi-OS Relocation & Knowledge Hub)",
         INTERNAL, path_val=str(path),
         metadata={"role": "Multi-OS staging, ledger, and relocation engine", "hub": True})

    # Inter-OS Hub 간선 연결
    cur = conn.cursor()
    for target_candidate, relation in [
        ("entity:os:cih_officeos", "bridges_os"),
        ("entity:dataset:PROJECT_RNASeq", "references_dataset"),
        ("entity:cell_line:CRISP-SS-001", "shares_context"),
    ]:
        cur.execute("SELECT 1 FROM nodes WHERE node_id = ?", (target_candidate,))
        if cur.fetchone():
            _link(ws_os_node, target_candidate, relation, weight=2.0)

    # 2. Projects 및 Ledgers 색인
    projects_dir = path / "projects"
    if projects_dir.exists():
        for p_dir in sorted(projects_dir.iterdir()):
            if not p_dir.is_dir() or p_dir.name.startswith("."):
                continue
            ledger_file = p_dir / "ledger.json"
            if not ledger_file.exists():
                continue

            try:
                ledger_data = json.loads(ledger_file.read_text(encoding="utf-8"))
            except Exception:
                continue

            proj_id = ledger_data.get("project_id", p_dir.name)
            proj_name = ledger_data.get("title") or ledger_data.get("project_name") or proj_id
            proj_node = f"entity:workspace:project:{proj_id}"

            _add(proj_node, NODE_ENTITY, f"Project: {proj_name}", INTERNAL,
                 path_val=str(p_dir), metadata={"project_id": proj_id, "status": ledger_data.get("status")})
            _link(ws_os_node, proj_node, "contains_project", weight=1.8)

            # 원본 레저 파일 노드
            f_ledger = f"file:workspace:projects/{proj_id}/ledger.json"
            sha256_ledger = hashlib.sha256(ledger_file.read_bytes()).hexdigest()
            _add(f_ledger, NODE_FILE, "ledger.json", INTERNAL, path_val=str(ledger_file),
                 sha256_val=sha256_ledger, mtime_val=ledger_file.stat().st_mtime)
            _link(proj_node, f_ledger, "has_ledger", weight=2.0)

            # Output 항목 수집 (스테이지별 및 플랫 둘 다 완벽 지원)
            all_outputs = list(ledger_data.get("outputs", []))
            for st in ledger_data.get("stages", []):
                for st_out in st.get("outputs", []):
                    st_out_copy = dict(st_out)
                    st_out_copy.setdefault("stage", st.get("name"))
                    all_outputs.append(st_out_copy)

            for out_item in all_outputs:
                out_id = out_item.get("output_id") or out_item.get("id")
                if not out_id:
                    continue
                out_node = f"entity:workspace:output:{proj_id}:{out_id}"
                out_title = out_item.get("name") or out_item.get("title") or out_id
                _add(out_node, NODE_ENTITY, out_title, INTERNAL,
                     metadata={"stage": out_item.get("stage"), "target_os": out_item.get("target_os")})
                _link(proj_node, out_node, "produced_output", weight=1.5)

                relocated_path_str = out_item.get("final_path") or out_item.get("relocated_path")
                if relocated_path_str:
                    rel_p = Path(relocated_path_str)
                    if rel_p.exists():
                        target_node_id = None
                        if str(rel_p).startswith(str(CIH_ROOT_DEFAULT)):
                            target_node_id = f"file:cih:{rel_p.relative_to(CIH_ROOT_DEFAULT)}"
                        elif str(rel_p).startswith(str(LEGACY_WORKSPACE_ROOT)):
                            target_node_id = f"file:berkana:{rel_p.relative_to(LEGACY_WORKSPACE_ROOT)}"
                        elif str(rel_p).startswith(str(REPO_ROOT)):
                            target_node_id = f"file:{rel_p.relative_to(REPO_ROOT)}"
                        else:
                            target_node_id = f"file:{rel_p}"

                        cur.execute("SELECT 1 FROM nodes WHERE node_id = ?", (target_node_id,))
                        if not cur.fetchone():
                            raw_b = rel_p.read_bytes()
                            sha = hashlib.sha256(raw_b).hexdigest()
                            _add(target_node_id, NODE_FILE, rel_p.name, INTERNAL,
                                 path_val=str(rel_p), sha256_val=sha, mtime_val=rel_p.stat().st_mtime)

                        _link(out_node, target_node_id, "relocated_to", weight=2.0,
                              evidence=f"Output relocated to {out_item.get('target_os')} / {out_item.get('target_plane')}")
                        _link(target_node_id, out_node, "relocated_from_workspace", weight=1.5)

    # 3. Staging 디렉토리 색인
    staging_dir = path / "staging"
    if staging_dir.exists():
        for st_file in sorted(staging_dir.iterdir()):
            if st_file.is_file() and not st_file.name.startswith("."):
                f_staging = f"file:workspace:staging/{st_file.name}"
                raw_b = st_file.read_bytes()
                sha = hashlib.sha256(raw_b).hexdigest()
                _add(f_staging, NODE_FILE, st_file.name, INTERNAL, path_val=str(st_file),
                     sha256_val=sha, mtime_val=st_file.stat().st_mtime)
                _link(ws_os_node, f_staging, "stages_file", weight=1.2)

    return {"nodes": nodes_count, "edges": edges_count}


__all__ = [
    "REPO_ROOT", "MOTHERBOX_ROOT", "REGISTRY_DB", "COMMUNITIES_DIR",
    "LEGACY_WORKSPACE_ROOT", "WORKSPACE_DATA_PLANE_DEFAULT",
    "PUBLIC", "INTERNAL", "CONFIDENTIAL", "GRADES",
    "NODE_FILE", "NODE_ENTITY", "NODE_WIKI_PAGE", "NODE_CLUSTER",
    "classify_document", "is_confidential_path", "get_access_state",
    "unlock_access", "lock_access", "mask_content_if_confidential",
    "parse_explicit_references", "init_registry_db", "upsert_node",
    "upsert_edge", "scan_and_index_file", "index_scaffold_database",
    "compute_label_propagation_clusters", "export_clusters_to_markdown", "research_unit",
    "is_index_excluded_path", "is_external_index_root", "EXTERNAL_INDEX_ALLOWLIST",
    "external_grade_for", "is_node_verified", "UNVERIFIED_SUMMARY_MARKER",
    "index_celltx_database", "index_public_db_catalog", "cluster_celltx_twin",
    "index_berkana_data_plane",
    "CIH_ROOT_DEFAULT", "index_cih_officeos",
    "WORKSPACE_ROOT_DEFAULT", "index_unified_workspace",
]

