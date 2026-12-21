-- 40-data/schemas/db/reference-v1.sql
-- Canonical schema for ReferenceRegistry (knowledge/reference-library/registry.sqlite)
-- Owner: shared-services/libs/drylab_reference_registry.py
PRAGMA user_version = 1;

CREATE TABLE IF NOT EXISTS ref_records (
    ref_key            TEXT PRIMARY KEY,
    doi                TEXT,
    title              TEXT,
    authors_json       TEXT,
    year               TEXT,
    journal            TEXT,
    zotero_key         TEXT,
    first_seen_utc     TEXT NOT NULL,
    last_used_utc      TEXT NOT NULL,
    uses               INTEGER NOT NULL DEFAULT 0,
    evidence_source    TEXT,
    evidence_sha256    TEXT,
    verdict_last       TEXT,
    status             TEXT NOT NULL DEFAULT 'unverified',
    title_norm         TEXT,
    abstract           TEXT
);

CREATE TABLE IF NOT EXISTS usages (
    ref_key          TEXT NOT NULL,
    manuscript_path  TEXT NOT NULL,
    manuscript_scope TEXT NOT NULL DEFAULT 'unclassified'
        CHECK (manuscript_scope IN ('repo', 'external', 'unclassified')),
    verdict          TEXT
        CONSTRAINT chk_usages_verdict CHECK (
            verdict IN (
                'CITED',
                'SUPPORTED',
                'OVERCLAIMED',
                'MISATTRIBUTED',
                'UNRELATED',
                'UNVERIFIABLE',
                'CONTRADICTED',
                'NUMERIC_MISMATCH',
                'VERIFIED_REAL',
                'UNVERIFIED',
                'HALLUCINATION'
            )
        ),
    checked_utc      TEXT NOT NULL,
    PRIMARY KEY (ref_key, manuscript_path)
);

CREATE INDEX IF NOT EXISTS idx_references_doi ON ref_records(doi);
CREATE INDEX IF NOT EXISTS idx_references_status ON ref_records(status);
CREATE INDEX IF NOT EXISTS idx_references_title_norm ON ref_records(title_norm);
