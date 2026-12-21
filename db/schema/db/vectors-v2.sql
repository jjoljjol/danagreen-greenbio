-- 40-data/schemas/db/vectors-v2.sql
-- Canonical schema for Neural Recall Vectors (MOTHERBOX_ROOT/vectors/vectors.sqlite)
-- Owner: shared-services/libs/drylab_neural_recall.py
--
-- v2 (2026-11-16): records how each embedding was produced. provider/model/device/origin
-- are written for NEW rows only. Rows created before v2 keep NULL there: their producing
-- runtime was never recorded, so they are deliberately not reclassified by inference.
PRAGMA user_version = 2;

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
    provider    TEXT,
    device      TEXT,
    origin      TEXT CHECK (
        origin IS NULL OR origin IN (
            'npu_embed_gemma_300m_real',
            'minilm_l6_v2_real',
            'sha256_seed_fallback_simulated'
        )
    ),
    created_at  TEXT NOT NULL,
    FOREIGN KEY(chunk_id) REFERENCES chunks(chunk_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_chunks_node ON chunks(node_id);
