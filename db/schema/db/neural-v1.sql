-- 40-data/schemas/db/neural-v1.sql
-- Canonical schema for Live Neural Link (MOTHERBOX_ROOT/registry/registry.sqlite)
-- Owner: shared-services/libs/drylab_neural_link.py
PRAGMA user_version = 1;

CREATE TABLE IF NOT EXISTS nodes (
    node_id       TEXT PRIMARY KEY,
    node_type     TEXT NOT NULL CHECK (length(node_type) > 0),
    name          TEXT NOT NULL,
    path          TEXT,
    grade         TEXT NOT NULL CHECK (grade IN ('PUBLIC', 'INTERNAL', 'CONFIDENTIAL')),
    sha256        TEXT,
    mtime         REAL,
    status        TEXT,
    metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS edges (
    edge_id       TEXT PRIMARY KEY,
    source_id     TEXT NOT NULL,
    target_id     TEXT NOT NULL,
    relation      TEXT NOT NULL,
    weight        REAL DEFAULT 1.0,
    evidence_text TEXT,
    FOREIGN KEY(source_id) REFERENCES nodes(node_id) ON DELETE CASCADE,
    FOREIGN KEY(target_id) REFERENCES nodes(node_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS clusters (
    cluster_id TEXT PRIMARY KEY,
    label      TEXT NOT NULL,
    node_count INTEGER DEFAULT 0,
    summary_md TEXT
);

CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_id);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_id);
