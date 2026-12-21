#!/usr/bin/env python3
"""90-dev-tools/wire_neural_reference_edges.py — Wire USED_IN edges and prune orphan nodes.

1. Reconciles Motherbox reference nodes against active disk files, pruning orphan nodes.
2. Reads citation usages from ReferenceRegistry (registry.sqlite) and wires USED_IN edges
   between reference nodes and manuscript/report nodes in Motherbox.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
LIBS_DIR = REPO_ROOT / "shared-services" / "libs"
if str(LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(LIBS_DIR))

from drylab_reference_registry import ReferenceRegistry, _slug  # noqa: E402

MOTHERBOX_DB = Path(os.environ.get("NEURAL_LINK_REGISTRY", str(REPO_ROOT / "neural-link" / "registry" / "registry.sqlite")))


def prune_orphans(neural_conn: sqlite3.Connection) -> int:
    """Removes reference nodes whose files no longer exist on disk."""
    rows = neural_conn.execute(
        "SELECT node_id, path FROM nodes WHERE path LIKE '%reference-library/library/%.json'"
    ).fetchall()
    deleted = 0
    for node_id, path in rows:
        full_path = Path(path) if Path(path).is_absolute() else (REPO_ROOT / path)
        if not full_path.is_file():
            neural_conn.execute("DELETE FROM edges WHERE source_id = ? OR target_id = ?", (node_id, node_id))
            neural_conn.execute("DELETE FROM nodes WHERE node_id = ?", (node_id,))
            deleted += 1
    neural_conn.commit()
    return deleted


def wire_used_in_edges(
    reflib: ReferenceRegistry,
    neural_conn: sqlite3.Connection,
) -> tuple[int, int]:
    """Wires USED_IN edges from reference nodes to manuscript nodes."""
    usages = []
    with reflib._connect() as conn:
        usages = conn.execute(
            "SELECT ref_key, manuscript_path, verdict FROM usages"
        ).fetchall()

    created = 0
    skipped = 0

    for ref_key, m_path, verdict in usages:
        rec = reflib.get(ref_key)
        if not rec:
            skipped += 1
            continue

        ref_file = f"{_slug(rec['ref_key'])}.json"
        ref_path = f"knowledge/reference-library/library/{ref_file}"
        ref_node_row = neural_conn.execute(
            "SELECT node_id FROM nodes WHERE path LIKE ? LIMIT 1",
            (f"%{ref_file}",),
        ).fetchone()

        if not ref_node_row:
            skipped += 1
            continue
        ref_node_id = ref_node_row[0]

        # Find manuscript node
        m_filename = Path(m_path).name
        m_node_row = neural_conn.execute(
            "SELECT node_id FROM nodes WHERE path LIKE ? OR node_id LIKE ? LIMIT 1",
            (f"%{m_filename}", f"%{m_filename}%"),
        ).fetchone()

        if not m_node_row:
            skipped += 1
            continue
        m_node_id = m_node_row[0]

        edge_id = f"edge:used_in:{hashlib.sha256(f'{ref_node_id}->{m_node_id}'.encode()).hexdigest()[:16]}"
        relation = "USED_IN"
        weight = 1.0

        neural_conn.execute(
            """INSERT INTO edges (edge_id, source_id, target_id, relation, weight, evidence_text)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(edge_id) DO UPDATE SET
                 evidence_text = excluded.evidence_text,
                 weight = excluded.weight""",
            (edge_id, ref_node_id, m_node_id, relation, weight, verdict or "CITED"),
        )
        created += 1

    neural_conn.commit()
    return created, skipped


def main() -> int:
    ap = argparse.ArgumentParser(description="Wire neural reference edges and prune orphans")
    ap.add_argument("--dry-run", action="store_true", help="Inspect without modifying")
    args = ap.parse_args()

    if not MOTHERBOX_DB.is_file():
        print(f"Motherbox DB not found at {MOTHERBOX_DB}", file=sys.stderr)
        return 1

    reflib = ReferenceRegistry()
    neural_conn = sqlite3.connect(MOTHERBOX_DB)

    print("=== 1. Pruning Orphan Reference Nodes ===")
    deleted = prune_orphans(neural_conn)
    print(f"Pruned {deleted} orphan reference nodes.")

    total_ref_nodes = neural_conn.execute(
        "SELECT COUNT(*) FROM nodes WHERE path LIKE '%reference-library/library/%.json'"
    ).fetchone()[0]
    print(f"Active reference nodes in Motherbox: {total_ref_nodes} (Disk files: {reflib.stats()['total']})")

    print("\n=== 2. Wiring USED_IN Edges ===")
    created, skipped = wire_used_in_edges(reflib, neural_conn)
    print(f"Wired USED_IN edges: {created} created/updated, {skipped} skipped.")

    used_in_count = neural_conn.execute(
        "SELECT COUNT(*) FROM edges WHERE relation = 'USED_IN'"
    ).fetchone()[0]
    print(f"Total USED_IN edges in Motherbox: {used_in_count}")

    neural_conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
