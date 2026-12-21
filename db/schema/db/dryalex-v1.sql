-- 40-data/schemas/db/dryalex-v1.sql
-- Canonical schema for DryAlex Knowledge Store (shared-services/dryalex/store/dryalex.db)
-- Owner: shared-services/dryalex/store/db.py
PRAGMA user_version = 1;

CREATE TABLE IF NOT EXISTS works (
    id                    TEXT PRIMARY KEY,
    doi                   TEXT UNIQUE,
    title                 TEXT NOT NULL,
    publication_year      INTEGER,
    cited_by_count        INTEGER DEFAULT 0,
    type                  TEXT DEFAULT 'article',
    authorships_json      TEXT,
    primary_location_json TEXT,
    open_access_json      TEXT,
    best_oa_location_json TEXT,
    referenced_works_json TEXT,
    data_provenance       TEXT NOT NULL,
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_works_doi ON works(doi);
CREATE INDEX IF NOT EXISTS idx_works_year ON works(publication_year);
CREATE INDEX IF NOT EXISTS idx_works_cited_count ON works(cited_by_count DESC);

CREATE TABLE IF NOT EXISTS citations (
    citing_doi TEXT NOT NULL,
    cited_doi  TEXT NOT NULL,
    provenance TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (citing_doi, cited_doi)
);

CREATE INDEX IF NOT EXISTS idx_citations_citing ON citations(citing_doi);
CREATE INDEX IF NOT EXISTS idx_citations_cited ON citations(cited_doi);

CREATE VIRTUAL TABLE IF NOT EXISTS titles_fts
    USING fts5(title, work_id UNINDEXED);
