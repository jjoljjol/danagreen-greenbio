#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""drylab_neural_pruner.py — Neural Link 마더박스 노드 생명주기 및 톰스톤 프루너 (v3.1 W1-7).

주요 기능:
  1. 노드 삭제/이동 시 'tombstone' 상태 전이 및 엣지 가중치 감쇠(Decay)
  2. 고아 학술/위키 링크(Dangling Links) 감지 및 knowledge/wiki/GAPS.md 연구 갭 자동 승격
  3. 만료된 임시/캐시 톰스톤 노드 및 고아 엣지 캐스케이드 정리(Cascade Prune)
"""
from __future__ import annotations

import datetime
import json
import logging
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
LIBS_DIR = Path(__file__).resolve().parent
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_neural_link import (
    MOTHERBOX_ROOT,
    REGISTRY_DB,
    init_registry_db,
)

logger = logging.getLogger("neural_pruner")
GAPS_FILE = REPO_ROOT / "knowledge" / "wiki" / "GAPS.md"


def mark_node_tombstone(conn: sqlite3.Connection, node_id: str, reason: str = "file_deleted") -> Dict[str, Any]:
    """노드를 tombstone 상태로 전이하고 연결된 엣지의 가중치를 감쇠."""
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with conn:
        # 노드 상태 및 메타데이터 갱신
        cur = conn.execute("SELECT status, metadata_json FROM nodes WHERE node_id = ?", (node_id,))
        row = cur.fetchone()
        if not row:
            return {"status": "not_found", "node_id": node_id}

        existing_meta = {}
        if row[1]:
            try:
                existing_meta = json.loads(row[1])
            except Exception:
                pass
        existing_meta["tombstone_at"] = now_iso
        existing_meta["tombstone_reason"] = reason

        conn.execute(
            "UPDATE nodes SET status = 'tombstone', metadata_json = ? WHERE node_id = ?",
            (json.dumps(existing_meta, ensure_ascii=False), node_id),
        )

        # 연결된 엣지 가중치 50% 감쇠 (soft decay)
        conn.execute(
            "UPDATE edges SET weight = weight * 0.5 WHERE source_id = ? OR target_id = ?",
            (node_id, node_id),
        )

    return {
        "status": "tombstone_marked",
        "node_id": node_id,
        "tombstone_at": now_iso,
        "reason": reason,
    }


def scan_and_promote_gaps(conn: sqlite3.Connection, output_file: Optional[Path] = None) -> List[Dict[str, Any]]:
    """고아 위키 링크 및 타깃 부재 노드를 탐지하여 GAPS.md에 미해결 연구 갭으로 승격."""
    target_path = output_file or GAPS_FILE
    target_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. 대상 타깃 노드가 존재하지 않거나 tombstone 또는 stub인 엣지 검색
    query = """
        SELECT e.edge_id, e.source_id, e.target_id, e.relation, e.evidence_text, n.status
        FROM edges e
        LEFT JOIN nodes n ON e.target_id = n.node_id
        WHERE n.node_id IS NULL OR n.status = 'tombstone' OR n.status = 'stub'
    """
    cur = conn.cursor()
    cur.execute(query)
    rows = cur.fetchall()

    gaps: List[Dict[str, Any]] = []
    for row in rows:
        edge_id, src, tgt, rel, ev, tgt_st = row
        if tgt_st == "tombstone":
            gap_type = "TOMBSTONE_REFERENCE"
        elif tgt_st == "stub":
            gap_type = "UNRESOLVED_STUB"
        else:
            gap_type = "DANGLING_MISSING_NODE"

        gaps.append({
            "edge_id": edge_id,
            "source_id": src,
            "target_id": tgt,
            "relation": rel,
            "gap_type": gap_type,
            "evidence": ev or "",
        })

    # 2. GAPS.md 렌더링. GAPS.md 는 추적 파일이므로, 렌더 결과가 이미 파일과 같으면 쓰지 않는다.
    #    타임스탬프를 넣지 않는 이유: 갱신 시각은 git 이력과 mtime 이 기록하며, 매 틱 갱신되는
    #    시각 필드는 스킵 판정을 어렵게 만들고 실제 마지막 갱신 시각과도 어긋난다.
    lines = [
        "# 🧭 Live Neural Link Research Gaps & Orphan Registry (GAPS.md)",
        "",
        "> **관리자**: Neural Link Watcher & Pruner (`drylab_neural_pruner.py`)",
        f"> **총 미해결 갭 수**: {len(gaps)}건",
        "",
        "본 문서는 노트북 전역 신경망(Motherbox)에서 파일 삭제, 미완성 위키링크(`[[...]]`), 혹은 참조 결손으로 발생한",
        "**'연구 단절 지점(Epistemic Gaps)'**을 실시간 집계하여 과학 연구팀이 채워넣을 연구 주제로 자동 승격한 원장입니다.",
        "",
        "---",
        "",
        "## 1. 실시간 결손 및 고아 링크 목록 (Active Knowledge Gaps)",
        "",
        "| 번호 | 참조 출발 노드 (Source) | 결손 대상 (Target Gap) | 관계 유형 | 결손 상태 | 증거 문맥 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for idx, g in enumerate(gaps[:200], start=1):
        lines.append(
            f"| {idx} | `{g['source_id']}` | `{g['target_id']}` | `{g['relation']}` | `{g['gap_type']}` | {g['evidence'][:60]} |"
        )

    if len(gaps) > 200:
        lines.append(f"| ... | *(총 {len(gaps)}건 중 상위 200건 표시)* | | | | |")

    lines.append("")
    lines.append("---")
    lines.append("*자동 생성: Neural Link Keeper Engine v3.1*")
    lines.append("")

    payload = "\n".join(lines).encode("utf-8")
    if target_path.is_file():
        try:
            if target_path.read_bytes() == payload:
                return gaps
        except OSError:
            pass
    target_path.write_bytes(payload)
    return gaps


def cascade_prune_expired_tombstones(conn: sqlite3.Connection, retention_days: int = 14) -> Dict[str, int]:
    """일정 기간 경과한 tombstone 노드 및 고아 엣지를 물리적으로 영구 삭제."""
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=retention_days)
    cutoff_iso = cutoff.isoformat()

    deleted_nodes = 0
    deleted_edges = 0

    with conn:
        # 1. 만료된 tombstone 노드 식별
        cur = conn.cursor()
        cur.execute("SELECT node_id, metadata_json FROM nodes WHERE status = 'tombstone'")
        to_delete: List[str] = []
        for nid, meta_str in cur.fetchall():
            if meta_str:
                try:
                    meta = json.loads(meta_str)
                    t_at = meta.get("tombstone_at")
                    if t_at and t_at < cutoff_iso:
                        to_delete.append(nid)
                except Exception:
                    pass

        # 2. 노드 삭제 (ON DELETE CASCADE로 연결된 엣지도 함께 제거됨)
        if to_delete:
            placeholders = ",".join("?" for _ in to_delete)
            conn.execute(f"DELETE FROM nodes WHERE node_id IN ({placeholders})", to_delete)
            deleted_nodes = len(to_delete)

        # 3. 추가 고아 엣지 정리
        cur.execute("""
            DELETE FROM edges WHERE
            source_id NOT IN (SELECT node_id FROM nodes) OR
            target_id NOT IN (SELECT node_id FROM nodes)
        """)
        deleted_edges = cur.rowcount

    return {
        "deleted_nodes": deleted_nodes,
        "deleted_orphan_edges": deleted_edges,
    }
