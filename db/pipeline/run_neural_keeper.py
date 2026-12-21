#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_neural_keeper.py — Live Neural Link 마더박스 Keeper 워커 & CLI (v3.1 W1-6).

사용법:
  python3 run_neural_keeper.py --incremental   # 변경 파일 증분 색인 (기본)
  python3 run_neural_keeper.py --full          # 마더박스 레지스트리+벡터+군집 전면 리빌드
  python3 run_neural_keeper.py --status        # 현재 마더박스 색인 및 가속기 상태 출력
  python3 run_neural_keeper.py --unlock 15     # 15분간 사령부 열람 토큰 발급
  python3 run_neural_keeper.py --lock          # 열람 토큰 즉시 폐기
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[2]
LIBS_DIR = REPO_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_neural_link import (
    CONFIDENTIAL,
    INTERNAL,
    MOTHERBOX_ROOT,
    PUBLIC,
    REGISTRY_DB,
    COMMUNITIES_DIR,
    compute_label_propagation_clusters,
    export_clusters_to_markdown,
    get_access_state,
    init_registry_db,
    lock_access,
    is_index_excluded_path,
    scan_and_index_file,
    unlock_access,
    index_berkana_data_plane,
    index_cih_officeos,
    index_unified_workspace,
)
from drylab_neural_recall import (
    get_accelerator_status,
    index_document_vectors,
    index_multiple_documents,
    init_vectors_db,
)



def do_scan_cycle(full: bool = False) -> Dict[str, Any]:
    """증분 또는 전체 색인 사이클."""
    conn = init_registry_db()
    vec_conn = init_vectors_db()

    if full:
        with conn:
            conn.execute("DELETE FROM edges;")
            conn.execute("DELETE FROM nodes;")
            conn.execute("DELETE FROM clusters;")
        with vec_conn:
            vec_conn.execute("DELETE FROM embeddings;")
            vec_conn.execute("DELETE FROM chunks;")

    target_extensions = {".md", ".json", ".py", ".yaml", ".yml", ".txt", ".csv"}
    scanned = 0
    indexed_nodes = 0
    confidential_count = 0

    files_to_scan: List[Path] = []
    # evidence, papers, control, knowledge, shared-services, agents
    scan_roots = [
        REPO_ROOT / "evidence",
        REPO_ROOT / "papers",
        REPO_ROOT / "control",
        REPO_ROOT / "knowledge",
        REPO_ROOT / "shared-services",
        REPO_ROOT / "agents",
    ]

    for s_root in scan_roots:
        if not s_root.exists():
            continue
        for root, dirs, files in os.walk(s_root):
            dirs[:] = [d for d in dirs if not is_index_excluded_path(Path(root) / d)]
            for f in files:
                p = Path(root) / f
                if p.suffix.lower() in target_extensions and not is_index_excluded_path(p):
                    files_to_scan.append(p)

    docs_to_index: List[tuple[str, str, str]] = []
    for p in files_to_scan:
        res = scan_and_index_file(conn, p, REPO_ROOT)
        scanned += 1
        indexed_nodes += 1
        if res["grade"] == CONFIDENTIAL:
            confidential_count += 1
        else:
            if p.suffix.lower() in {".md", ".txt"}:
                try:
                    text = p.read_text(encoding="utf-8", errors="replace")
                    node_id = f"wiki:{p.stem}" if "knowledge/wiki" in str(p) else f"file:{str(p.relative_to(REPO_ROOT))}"
                    docs_to_index.append((node_id, text, res["grade"]))
                except Exception:
                    pass

    # Inter-OS Live Bridges: workspace data-plane, CIH_OfficeOS, Unified Workspace
    b_res = index_berkana_data_plane(conn)
    cih_res = index_cih_officeos(conn)
    ws_res = index_unified_workspace(conn)

    # 일괄 벡터 색인 (배치 최적화)
    total_chunks = index_multiple_documents(vec_conn, docs_to_index, batch_size=128)

    # 라벨 전파 군집화 — 연구 단위별로 분할하고, 군집 보고서에 단위를 함께 기록한다.
    clusters = compute_label_propagation_clusters(conn)
    cluster_labels = {row[0]: row[1] for row in conn.execute("SELECT cluster_id, label FROM clusters")}
    community_files = export_clusters_to_markdown(clusters, out_dir=COMMUNITIES_DIR, labels=cluster_labels)

    # 마더박스 실제 DB 총계 쿼리
    actual_nodes = conn.execute("SELECT count(*) FROM nodes").fetchone()[0]
    actual_edges = conn.execute("SELECT count(*) FROM edges").fetchone()[0]

    # 마더박스 MANIFEST 갱신
    manifest_path = MOTHERBOX_ROOT / "MANIFEST.json"
    manifest_data = {
        "schema": "neural-link-motherbox",
        "version": "1.1.0",
        "last_updated": datetime.datetime.now().isoformat(),
        "total_files_scanned": scanned,
        "total_nodes": actual_nodes,
        "total_edges": actual_edges,
        "total_chunks_embedded": total_chunks,
        "confidential_nodes": confidential_count,
        "cluster_count": len(clusters),
        "accelerator": get_accelerator_status(),
        "inter_os_bridges": {
            "berkana": b_res,
            "cih_officeos": cih_res,
            "unified_workspace": ws_res,
        },
    }
    manifest_path.write_text(json.dumps(manifest_data, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "status": "success",
        "mode": "full" if full else "incremental",
        "files_scanned": scanned,
        "inter_os_bridges": {
            "berkana": b_res,
            "cih_officeos": cih_res,
            "unified_workspace": ws_res,
        },
        "chunks_embedded": total_chunks,
        "confidential_count": confidential_count,
        "clusters_detected": len(clusters),
        "communities_exported": len(community_files),
        "manifest": str(manifest_path),
    }


def do_status() -> Dict[str, Any]:
    """마더박스 현재 상태 조회."""
    conn = init_registry_db()
    c = conn.cursor()
    c.execute("SELECT count(*) FROM nodes")
    node_cnt = c.fetchone()[0]
    c.execute("SELECT count(*) FROM edges")
    edge_cnt = c.fetchone()[0]
    c.execute("SELECT count(*) FROM nodes WHERE grade = ?", (CONFIDENTIAL,))
    conf_cnt = c.fetchone()[0]

    access_st = get_access_state()
    accel_st = get_accelerator_status()

    return {
        "motherbox_root": str(MOTHERBOX_ROOT),
        "total_nodes": node_cnt,
        "total_edges": edge_cnt,
        "confidential_nodes": conf_cnt,
        "access_state": access_st,
        "accelerator": accel_st,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--incremental", action="store_true", help="증분 파일 색인")
    g.add_argument("--full", action="store_true", help="전체 마더박스 리빌드")
    g.add_argument("--status", action="store_true", help="마더박스 상태 출력")
    g.add_argument("--unlock", type=int, metavar="MINUTES", help="열람 토큰 발급 (분)")
    g.add_argument("--lock", action="store_true", help="열람 토큰 즉시 폐기")
    args = parser.parse_args()

    if args.status:
        res = do_status()
    elif args.unlock:
        res = unlock_access(ttl_minutes=args.unlock)
    elif args.lock:
        res = lock_access()
    elif args.full or args.incremental:
        res = do_scan_cycle(full=args.full)
    else:
        res = {"error": "명령 옵션 필요"}

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
