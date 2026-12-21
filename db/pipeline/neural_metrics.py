#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""neural_metrics.py — 보고용 Live Neural Link 지표를 단일 모집단 정의로 출력한다.

왜 필요한가: 이전 보고에서 노드 수를 `SELECT count(*) FROM nodes WHERE status != 'tombstone'`
으로 세었는데, SQL 에서 `status != 'tombstone'` 은 `status IS NULL` 행을 **조용히 제외**한다.
레거시 1,694건이 빠져 노드 3,700(indexed 3,652 + anchored 48)이 보고됐지만 실제 총계는 5,394였다.
엣지·클러스터는 전체값이었으므로 세 지표가 서로 다른 모집단을 섞고 있었다.

따라서 여기서는 모든 지표의 모집단을 이름에 드러내고, 파생 지표의 불일치도 함께 보고한다:

    nodes.total / nodes.by_status[...] / edges / clusters.table / clusters.communities / gaps

Usage:
    python3 90-dev-tools/neural_metrics.py
    python3 90-dev-tools/neural_metrics.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIBS = PROJECT_ROOT / "shared-services" / "libs"
if str(LIBS) not in sys.path:
    sys.path.insert(0, str(LIBS))

from drylab_neural_link import COMMUNITIES_DIR, MOTHERBOX_ROOT, REGISTRY_DB  # noqa: E402

GAPS_FILE = PROJECT_ROOT / "knowledge" / "wiki" / "GAPS.md"
GAP_COUNT_RE = re.compile(r"총 미해결 갭 수\*\*:\s*(?P<count>\d+)\s*건")


def stray_databases(root: Path = MOTHERBOX_ROOT) -> list[str]:
    """motherbox 바로 아래에 남은 빈/무테이블 sqlite.

    2026-11-13 실측: `neural-link/registry.sqlite`·`vectors.sqlite` 가 0바이트로 남아 있었고
    실제 데이터는 `registry/`·`vectors/` 하위에 있었다. 상위 경로를 읽는 도구는 "노드 0"을
    정상값처럼 보고하므로, 존재 자체를 경고한다.
    """
    found: list[str] = []
    for path in sorted(root.glob("*.sqlite")):
        if not path.is_file():
            continue
        if path.stat().st_size == 0:
            found.append(f"{path} (0 bytes)")
            continue
        try:
            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
                tables = conn.execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
        except sqlite3.Error:
            found.append(f"{path} (unreadable)")
            continue
        if tables == 0:
            found.append(f"{path} (no tables)")
    return found


def _gap_count(path: Path = GAPS_FILE) -> Optional[int]:
    """GAPS.md 가 선언한 미해결 갭 수. 파일이 없으면 None (0으로 단정하지 않는다)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = GAP_COUNT_RE.search(text)
    return int(match.group("count")) if match else None


def collect(
    db_path: Optional[Path] = None,
    communities_dir: Optional[Path] = None,
    gaps_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """지표를 모집단 이름과 함께 수집한다. DB 가 없으면 예외 대신 상태를 돌려준다."""
    db = Path(db_path or REGISTRY_DB)
    if not db.is_file() or db.stat().st_size == 0:
        return {"db": str(db), "available": False}

    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        total = conn.execute("SELECT count(*) FROM nodes").fetchone()[0]
        by_status = {
            "(null)" if status is None else str(status): count
            for status, count in conn.execute(
                "SELECT status, count(*) FROM nodes GROUP BY status ORDER BY 2 DESC"
            )
        }
        edges = conn.execute("SELECT count(*) FROM edges").fetchone()[0]
        clusters = conn.execute("SELECT count(*) FROM clusters").fetchone()[0]
    finally:
        conn.close()

    # 군집 스냅샷은 `cluster_<번호>.md` 뿐이다. 같은 폴더의 COMMUNITIES_INDEX.md(인덱스)와
    # cluster_scaffold_twin.md(큐레이션 보고서)까지 세면 테이블보다 항상 +2 가 된다(실측).
    snapshots = sum(
        1 for path in Path(communities_dir or COMMUNITIES_DIR).glob("cluster_*.md")
        if path.stem.removeprefix("cluster_").isdigit()
    )
    return {
        "db": str(db),
        "available": True,
        "nodes": {"total": total, "by_status": by_status},
        "edges": edges,
        "clusters": {"table": clusters, "snapshots": snapshots,
                     "mismatch": snapshots - clusters},
        "gaps": _gap_count(Path(gaps_file or GAPS_FILE)),
    }


def render(metrics: Dict[str, Any]) -> str:
    if not metrics.get("available"):
        return f"neural metrics UNAVAILABLE: {metrics.get('db')} (missing or 0 bytes)"
    nodes = metrics["nodes"]
    statuses = ", ".join(f"{name} {count}" for name, count in nodes["by_status"].items())
    clusters = metrics["clusters"]
    gaps = metrics["gaps"]
    lines = [
        f"nodes.total {nodes['total']} ({statuses})",
        f"edges {metrics['edges']}",
        f"clusters.table {clusters['table']} "
        f"(snapshots {clusters['snapshots']}, mismatch {clusters['mismatch']:+d})",
        f"gaps {gaps if gaps is not None else 'UNKNOWN (GAPS.md unreadable)'}",
    ]
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Live Neural Link 지표를 모집단과 함께 출력")
    parser.add_argument("--json", action="store_true", help="emit metrics as JSON")
    parser.add_argument("--strict", action="store_true",
                        help="exit non-zero when a stray empty database sits at the motherbox root")
    args = parser.parse_args(argv)
    metrics = collect()
    strays = stray_databases()
    for entry in strays:
        print(f"WARN stray empty database at motherbox root: {entry}", file=sys.stderr)
    print(json.dumps(metrics, ensure_ascii=False, indent=2) if args.json else render(metrics))
    if args.strict and strays:
        return 1
    return 0 if metrics.get("available") else 1


if __name__ == "__main__":
    raise SystemExit(main())
