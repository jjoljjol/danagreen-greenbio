#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_neural_external_ingest.py — 승인 외부 루트 뉴럴링크 인제스트 (2026-12-08).

대상 (사용자 명시 승인):
  - ext_dana1: <EXTERNAL_MOUNT>/1_Danagreen (57G)
  - ext_gasan: <EXTERNAL_MOUNT>/2_GasanData (2.3G)
  - dl_external: <HOME>/다운로드/Danagreen (53G)

정책:
  - 텍스트 네이티브(.md/.txt/.csv/.tsv/.json/.yaml/.yml/.py/.typ)는 본문 색인.
  - 오피스(.docx/.pptx/.pdf/.xlsx)는 텍스트 추출 후 색인 (추출 실패 시 파일명 노드).
  - 그 외 바이너리(영상/이미지/아카이브/hwp)는 파일명 노드만 — 벡터 없음.
  - 등급은 external_grade_for (기본 INTERNAL, 민감 키워드 CONFIDENTIAL).
  - CONFIDENTIAL은 읽지 않고 건너뛴다 (keeper와 동일 fail-closed).
  - node_id = ext:<ns>:<rel> — 기존 네임스페이스와 충돌 없음.

사용법:
  WORKSPACE_PYTHON runner로 실행 (docx/pptx/pypdf/openpyxl 추출용):
    <DRYLAB_WORKSPACE_ROOT>/workspace/.venv_linux/bin/python3 run_neural_external_ingest.py --dry-run
    <DRYLAB_WORKSPACE_ROOT>/workspace/.venv_linux/bin/python3 run_neural_external_ingest.py --roots ext_dana1 --limit 500
    nohup .../python3 run_neural_external_ingest.py --full > /tmp/neural_ext_ingest.log 2>&1 &
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
LIBS_DIR = REPO_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_neural_link import (  # noqa: E402
    CONFIDENTIAL,
    EXTERNAL_INDEX_ALLOWLIST,
    INTERNAL,
    MOTHERBOX_ROOT,
    NODE_ENTITY,
    NODE_FILE,
    NODE_WIKI_PAGE,
    SECRET_REGEXES,
    external_grade_for,
    init_registry_db,
    is_external_index_root,
    is_index_excluded_path,
    parse_explicit_references,
    upsert_edge,
    upsert_node,
)

def _external_roots() -> Dict[str, Path]:
    env = {
        "ext_dana1": "EXTERNAL_INDEX_ROOT_1",
        "ext_gasan": "EXTERNAL_INDEX_ROOT_2",
        "dl_external": "EXTERNAL_INDEX_ROOT_DOWNLOADS",
    }
    out: Dict[str, Path] = {}
    for k, e in env.items():
        v = os.environ.get(e)
        if v:
            out[k] = Path(v)
    return out


EXTERNAL_ROOTS: Dict[str, Path] = _external_roots()

TEXT_EXTS = {".md", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".py", ".typ"}
OFFICE_EXTS = {".docx", ".pptx", ".pdf", ".xlsx"}
FILENAME_ONLY_EXTS = {
    ".doc", ".ppt", ".xls", ".hwp", ".hwpx", ".png", ".jpg", ".jpeg", ".bmp",
    ".svg", ".mp4", ".avi", ".mov", ".zip", ".gz", ".7z", ".tar", ".pzfx",
    ".tif", ".tiff", ".dat", ".exe", ".msi",
}
CONTENT_SIZE_CAP = 30 * 1024 * 1024  # 30MB 초과는 파일명 노드만
VECTOR_CHARS = 20000  # 벡터 입력 상한 (M5: 초과분은 메타에 기록하고 자른다)


def _extract_docx(p: Path) -> str:
    from docx import Document

    d = Document(str(p))
    parts = [para.text for para in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(t for t in parts if t and t.strip())


def _extract_pptx(p: Path) -> str:
    from pptx import Presentation

    prs = Presentation(str(p))
    out: List[str] = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                out.append(shape.text)
            if shape.has_table:
                for row in shape.table.rows:
                    out.append(" | ".join(c.text for c in row.cells))
    return "\n".join(t for t in out if t and t.strip())


def _extract_pdf(p: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(p))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _extract_xlsx(p: Path) -> str:
    import openpyxl

    wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
    out: List[str] = []
    for ws in wb.worksheets:
        out.append(f"# sheet: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            vals = [str(v) for v in row if v is not None and str(v).strip()]
            if vals:
                out.append(" | ".join(vals))
    return "\n".join(out)


EXTRACTORS = {
    ".docx": _extract_docx,
    ".pptx": _extract_pptx,
    ".pdf": _extract_pdf,
    ".xlsx": _extract_xlsx,
}


def _over_size_cap(p: Path) -> Optional[bool]:
    """크기 상한 초과 여부 (M2 단일 정본). True=초과, False=정상, None=stat 실패."""
    try:
        return p.stat().st_size > CONTENT_SIZE_CAP
    except OSError:
        return None


def extract_text(p: Path) -> Tuple[str, str]:
    """(텍스트, 출처) 반환. 출처: native/office/filename_only/failed."""
    suf = p.suffix.lower()
    if suf in FILENAME_ONLY_EXTS:
        # M5: 바이너리 정책 확장자는 추출 시도 없이 파일명 노드.
        return "", "filename_only"
    if suf in TEXT_EXTS:
        # M2: 네이티브 텍스트도 크기 상한 적용 (무제한 read OOM 방지).
        over = _over_size_cap(p)
        if over is None:
            return "", "failed"
        if over:
            return "", "filename_only"
        try:
            return p.read_text(encoding="utf-8", errors="replace"), "native"
        except OSError:
            return "", "failed"
    if suf in OFFICE_EXTS:
        over = _over_size_cap(p)
        if over is None:
            return "", "failed"
        if over:
            return "", "filename_only"
        fn = EXTRACTORS.get(suf)
        if fn is None:
            return "", "filename_only"
        try:
            text = fn(p)
            if text and text.strip():
                return text, "office"
            return "", "filename_only"
        except Exception:
            return "", "filename_only"
    return "", "filename_only"


def walk_external(roots: Dict[str, Path], stats: Optional[Dict[str, Any]] = None):
    for ns, root in roots.items():
        if not root.exists():
            if stats is not None:
                stats.setdefault("missing_roots", []).append(ns)
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not is_index_excluded_path(Path(dirpath) / d)]
            for f in filenames:
                yield ns, Path(dirpath) / f


def ingest(roots: Dict[str, Path], limit: int = 0, dry_run: bool = False,
           with_vectors: bool = True, office: bool = True) -> Dict[str, Any]:
    # C4: allowlist fail-closed — 승인되지 않은 루트는 경고만 하고 넘기지 않고 즉시 중단.
    for _ns, _root in roots.items():
        if not is_external_index_root(_root):
            raise ValueError(
                f"refuse: root '{_ns}={_root}' not in EXTERNAL_INDEX_ALLOWLIST")
    stats: Dict[str, Any] = {
        "roots": list(roots.keys()),
        "scanned": 0, "nodes": 0, "filename_only": 0, "office_text": 0,
        "native_text": 0, "confidential_skipped": 0, "confidential_content_skipped": 0,
        "excluded_skipped": 0, "truncated_vectors": 0,
        "failed": 0, "chunks": 0, "by_root": {}, "by_ext": {},
    }
    # M4: 중간 예외 시에도 커넥션을 반환한다 (WAL 락 방치 금지).
    conn: Any = None
    vec_conn: Any = None
    docs: List[Tuple[str, str, str]] = []
    try:
        if not dry_run:
            from drylab_neural_recall import index_multiple_documents, init_vectors_db

            conn = init_registry_db()
            vec_conn = init_vectors_db() if with_vectors else None

        for ns, p in walk_external(roots, stats):
            if limit and stats["scanned"] >= limit:
                break
            stats["scanned"] += 1
            r = stats["by_root"].setdefault(ns, {"scanned": 0, "nodes": 0})
            r["scanned"] += 1

            if is_index_excluded_path(p):
                stats["excluded_skipped"] += 1
                continue
            grade = external_grade_for(str(p))
            if grade == CONFIDENTIAL:
                stats["confidential_skipped"] += 1
                continue
            # M5: 제외·대외비 스킵 이후에만 확장자 집계 (스킵 선계수 방지).
            ekey = p.suffix.lower() or "(noext)"
            stats["by_ext"][ekey] = stats["by_ext"].get(ekey, 0) + 1
            try:
                rel = str(p.relative_to(roots[ns]))
            except ValueError:
                rel = p.name
            node_id = f"ext:{ns}:{rel}"
            if dry_run:
                stats["nodes"] += 1
                r["nodes"] += 1
                continue
            try:
                mtime = p.stat().st_mtime
                if not office and p.suffix.lower() in OFFICE_EXTS:
                    text, origin = "", "filename_only"
                else:
                    text, origin = extract_text(p)
            except OSError:
                stats["failed"] += 1
                continue
            # C2: 본문 기반 시크릿 게이트 (fail-closed) — 경로 검사를 통과해도 본문에
            # 시크릿 패턴이 있으면 벡터·링크에 넣지 않고 스킵한다.
            if text and text.strip():
                if any(rx.search(text) for rx in SECRET_REGEXES):
                    stats["confidential_skipped"] += 1
                    stats["confidential_content_skipped"] += 1
                    continue
            # C3: 내용 해시 — 본문이 있으면 내용 해시, 파일명 노드는 sha256=None +
            # 메타에 사유 기록 (mtime 문자열 해시를 sha256에 넣지 않는다).
            if text and text.strip() and origin in ("native", "office"):
                sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
                # M5: 벡터 절단은 투명하게 기록한다 (무음 절단 금지).
                meta = {"src_abs": str(p), "origin": origin,
                        "text_len": len(text),
                        "vector_truncated": len(text) > VECTOR_CHARS}
            else:
                sha = None
                try:
                    fsize = p.stat().st_size
                except OSError:
                    fsize = -1
                meta = {"src_abs": str(p), "origin": origin,
                        "sha_unverified": "filename_only", "size": fsize}
            status = "indexed" if origin in ("native", "office") else "filename_only"
            upsert_node(conn, node_id=node_id, node_type=NODE_FILE, name=p.name,
                        path=node_id, grade=grade or INTERNAL, sha256=sha,
                        mtime=mtime, status=status, metadata=meta)
            if origin == "native":
                stats["native_text"] += 1
            elif origin == "office":
                stats["office_text"] += 1
            else:
                stats["filename_only"] += 1
            stats["nodes"] += 1
            r["nodes"] += 1
            if text and text.strip() and with_vectors:
                vtext = text[:VECTOR_CHARS]
                if len(text) > VECTOR_CHARS:
                    stats["truncated_vectors"] += 1
                docs.append((node_id, vtext, grade))
                refs = parse_explicit_references(vtext)
                for w in refs.get("wikilinks", [])[:10]:
                    upsert_node(conn, node_id=f"wiki:{w}", node_type=NODE_WIKI_PAGE,
                                name=w, grade=INTERNAL)
                    upsert_edge(conn, source_id=node_id, target_id=f"wiki:{w}",
                                relation="wikilink", weight=1.0)

        if not dry_run and with_vectors and docs:
            from drylab_neural_recall import index_multiple_documents

            stats["chunks"] = index_multiple_documents(vec_conn, docs, batch_size=64)
    finally:
        for _c in (conn, vec_conn):
            if _c is not None:
                try:
                    _c.close()
                except Exception:
                    pass
    stats["allowlist"] = list(EXTERNAL_INDEX_ALLOWLIST)
    stats["allowlist_ok"] = all(is_external_index_root(r) for r in roots.values())
    return stats


def anchor_single_evidence(path: Path) -> None:
    """이번 실행이 쓴 증거 파일 1건만 MANIFEST에 앵커한다.

    verify_evidence_integrity --dir는 evidence 전체를 재해시하므로
    인제스트 후 매번 돌리면 수천 파일을 다시 읽고 MANIFEST churn을 일으킨다.
    여기서는 방금 쓴 파일의 sha256/size 1건만 upsert하고 키 순서만 정렬한다.
    실패하면 호출자가 무시한다 (best effort — 인제스트 결과는 유지).
    """
    ev_dir = REPO_ROOT / "evidence"
    try:
        rel = path.relative_to(ev_dir).as_posix()
    except ValueError:
        rel = path.name
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    manifest_path = ev_dir / "MANIFEST.json"
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = payload.get("entries", {}) if isinstance(payload, dict) else {}
        if not isinstance(entries, dict):
            entries = {}
    except (OSError, ValueError):
        payload = {"version": "1.0", "updated_at": now_iso, "total_files": 0, "entries": {}}
        entries = payload["entries"]
    prev = entries.get(rel) if isinstance(entries.get(rel), dict) else {}
    prev_sha = prev.get("sha256")
    new_sha = h.hexdigest()
    changed = bool(prev_sha and prev_sha != new_sha)
    entries[rel] = {
        "sha256": new_sha,
        "size_bytes": path.stat().st_size,
        "first_seen": prev.get("first_seen", now_iso),
        "previous_sha256": prev_sha if changed else prev.get("previous_sha256"),
        "reanchored_at": now_iso if changed else None,
        "reanchored_by": "run_neural_external_ingest (single-file anchor)" if changed else None,
    }
    payload["entries"] = dict(sorted(entries.items()))
    payload["total_files"] = len(payload["entries"])
    payload["updated_at"] = now_iso
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--roots", default="",
                    help="comma-separated subset of ext_dana1,ext_gasan,dl_external")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-vectors", action="store_true")
    ap.add_argument("--no-office", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    roots = EXTERNAL_ROOTS
    if args.roots:
        want = {s.strip() for s in args.roots.split(",") if s.strip()}
        unknown = want - set(EXTERNAL_ROOTS)
        if unknown:
            ap.error(f"unknown --roots keys: {sorted(unknown)} "
                     f"(choose from {sorted(EXTERNAL_ROOTS)})")
        roots = {k: v for k, v in EXTERNAL_ROOTS.items() if k in want}
    stats = ingest(roots, limit=args.limit, dry_run=args.dry_run,
                   with_vectors=not args.no_vectors, office=not args.no_office)
    stats["ts"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
    else:
        if not args.dry_run:
            stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            default_out = REPO_ROOT / "evidence" / f"EXP-NEURAL-EXT-INGEST-{stamp}.json"
            default_out.write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
            print(f"evidence: {default_out}")
            # M4: 증거 원장 앵커 — 이번 파일 1건만 (전체 재검증 금지, best effort).
            try:
                anchor_single_evidence(default_out)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
