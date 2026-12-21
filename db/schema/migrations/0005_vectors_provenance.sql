-- target_version: 2
-- Migrates $NEURAL_LINK_ROOT/vectors/vectors.sqlite from user_version 1 to 2.
-- Adds per-embedding provenance columns. No UPDATE statements: rows indexed before
-- this migration have no recorded producer evidence, so provider/device/origin stay
-- NULL and the existing `model` value is left exactly as it was.
ALTER TABLE embeddings ADD COLUMN provider TEXT;
ALTER TABLE embeddings ADD COLUMN device TEXT;
ALTER TABLE embeddings ADD COLUMN origin TEXT CHECK (
    origin IS NULL OR origin IN (
        'npu_embed_gemma_300m_real',
        'minilm_l6_v2_real',
        'sha256_seed_fallback_simulated'
    )
);

PRAGMA user_version = 2;
