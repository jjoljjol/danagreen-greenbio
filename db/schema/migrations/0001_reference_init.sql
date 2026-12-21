-- target_version: 1
-- Migrates knowledge/reference-library/registry.sqlite from user_version 0 to 1.
-- Recreates usages with PRIMARY KEY (ref_key, manuscript_path) so that verdict
-- updates overwrite in-place instead of accumulating duplicate rows.

CREATE TABLE IF NOT EXISTS usages_v1 (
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

INSERT INTO usages_v1 (ref_key, manuscript_path, manuscript_scope, verdict, checked_utc)
SELECT ref_key,
       manuscript_path,
       CASE WHEN manuscript_path NOT LIKE '/%' AND manuscript_path NOT LIKE '..%' THEN 'repo' ELSE 'unclassified' END,
       verdict,
       checked_utc
  FROM usages;

DROP TABLE usages;
ALTER TABLE usages_v1 RENAME TO usages;

CREATE INDEX IF NOT EXISTS idx_references_title_norm ON ref_records(title_norm);

PRAGMA user_version = 1;
