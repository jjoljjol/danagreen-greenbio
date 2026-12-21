-- 40-data/schemas/db/vectors-v1.sql
-- Canonical schema for Neural Recall Vectors (MOTHERBOX_ROOT/vectors/vectors.sqlite)
-- Owner: shared-services/libs/drylab_neural_recall.py
PRAGMA user_version = 1;

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id    TEXT PRIMARY KEY,
    node_id     TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content     TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    grade       TEXT NOT NULL CHECK (grade IN ('PUBLIC', 'INTERNAL'))
);

CREATE TABLE IF NOT EXISTS embeddings (
    chunk_id    TEXT PRIMARY KEY,
    vector_blob BLOB NOT NULL,
    dim         INTEGER NOT NULL CHECK (dim IN (384, 768)),
    model       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    FOREIGN KEY(chunk_id) REFERENCES chunks(chunk_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_chunks_node ON chunks(node_id);
