-- AI-ready 2층(Z7) 거울 스키마 골격.
-- 정본은 Z3 JSON outcome record다. 이 DB는 언제든 삭제 후 재생성할 수 있는 파생물이다.
-- 이번 단계는 11종 중 신규 3종(transforms, ontology_nodes, ontology_edges)과
-- 감사 기록(transform_audits)의 골격만 잡는다. prediction.sqlite 본체는 3단계에서 만든다.
-- registry.sqlite에는 어떤 테이블도 추가하지 않는다. 서지 연결은 ref_key 문자열로만 한다.

PRAGMA foreign_keys = ON;

-- 변환 규칙 원장. 규칙이 코드에만 있으면 변환 이력을 설명할 수 없다.
CREATE TABLE IF NOT EXISTS transforms (
    transform_id   TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL DEFAULT '1.0',
    name           TEXT NOT NULL,
    version        TEXT NOT NULL,
    rule           TEXT NOT NULL,
    applies_to     TEXT,              -- JSON array of source_type
    input_fields   TEXT,              -- JSON array
    output_fields  TEXT,              -- JSON array
    status         TEXT NOT NULL DEFAULT 'draft'
                   CHECK (status IN ('draft', 'active', 'retired')),
    author         TEXT,
    created_utc    TEXT NOT NULL
);

-- 온톨로지 노드. 용어의 정체를 고정한다.
CREATE TABLE IF NOT EXISTS ontology_nodes (
    node_id        TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL DEFAULT '1.0',
    kind           TEXT NOT NULL
                   CHECK (kind IN ('material', 'system', 'condition',
                                   'metric', 'method', 'process', 'concept')),
    label          TEXT NOT NULL,
    canonical_id   TEXT,
    created_utc    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ontology_node_aliases (
    node_id TEXT NOT NULL REFERENCES ontology_nodes(node_id),
    alias   TEXT NOT NULL,
    PRIMARY KEY (node_id, alias)
);

-- 온톨로지 엣지. 근거 없는 연결은 만들지 않는다.
CREATE TABLE IF NOT EXISTS ontology_edges (
    edge_id        TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL DEFAULT '1.0',
    subject_id     TEXT NOT NULL REFERENCES ontology_nodes(node_id),
    predicate      TEXT NOT NULL
                   CHECK (predicate IN ('part_of', 'has_role', 'measured_by',
                                        'produced_by', 'same_as', 'derived_from')),
    object_id      TEXT NOT NULL REFERENCES ontology_nodes(node_id),
    confidence     REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    created_utc    TEXT NOT NULL
);

-- 변환 감사. 원본·변환본 양쪽 해시를 고정해 사후 변조를 잡는다.
CREATE TABLE IF NOT EXISTS transform_audits (
    audit_id       TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL DEFAULT '1.0',
    source_id      TEXT NOT NULL,
    source_sha256  TEXT NOT NULL,
    record_id      TEXT NOT NULL,
    record_sha256  TEXT NOT NULL,
    verdict        TEXT NOT NULL CHECK (verdict IN ('PASS', 'NEED_REVIEW', 'FAIL')),
    checked_utc    TEXT NOT NULL,
    human_required INTEGER NOT NULL DEFAULT 0 CHECK (human_required IN (0, 1)),
    confirmed_by   TEXT,
    notes          TEXT
);

-- ---------------------------------------------------------------------------
-- 거울 본체(2층 파생). Z3 JSON 정본에서 매 생성마다 다시 채운다.
-- 이 표를 손으로 고치는 경로는 없다.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS records (
    record_id         TEXT PRIMARY KEY,
    record_version    INTEGER NOT NULL DEFAULT 1,
    date              TEXT NOT NULL,
    experiment_type   TEXT NOT NULL,
    audit_status      TEXT NOT NULL,
    factcheck_verdict TEXT,
    completeness      REAL NOT NULL DEFAULT 0.0,
    ref_key           TEXT,           -- registry.sqlite 는 읽기만; 이 문자열로만 연결한다
    source_path       TEXT NOT NULL,
    source_sha256     TEXT NOT NULL,
    record_sha256     TEXT NOT NULL,
    json              TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS record_outcomes (
    record_id     TEXT NOT NULL REFERENCES records(record_id),
    -- 같은 레코드에 같은 지표·시점 값이 여러 개 있을 수 있다(예: cell line 6/8/1/2개).
    -- 그래서 키는 값 순번(ordinal)이다.
    ordinal       INTEGER NOT NULL,
    metric        TEXT NOT NULL,
    value         REAL NOT NULL,
    unit          TEXT NOT NULL,
    method        TEXT NOT NULL,
    timepoint     TEXT NOT NULL,
    n             INTEGER,
    mean          REAL,
    sd            REAL,
    evidence_span TEXT,
    PRIMARY KEY (record_id, ordinal)
);

-- 카드 v2 의 design 블록. outcome 은 아직 빈 슬롯이다.
CREATE TABLE IF NOT EXISTS card_design (
    ode_id        TEXT PRIMARY KEY,
    kind          TEXT,
    status        TEXT,
    equation      TEXT,
    executor      TEXT,
    inputs_count  INTEGER NOT NULL DEFAULT 0,
    outcome_count INTEGER NOT NULL DEFAULT 0,
    design_json   TEXT NOT NULL
);

-- 이 거울이 어떤 정본에서 만들어졌는지. 두 번 생성해도 같은 값이 나온다.
CREATE TABLE IF NOT EXISTS mirror_sources (
    path   TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    rows   INTEGER NOT NULL DEFAULT 0,
    kind   TEXT NOT NULL CHECK (kind IN ('schema', 'cards', 'record'))
);

CREATE INDEX IF NOT EXISTS idx_transform_audits_record
    ON transform_audits(record_id);
CREATE INDEX IF NOT EXISTS idx_ontology_edges_subject
    ON ontology_edges(subject_id);
CREATE INDEX IF NOT EXISTS idx_ontology_edges_object
    ON ontology_edges(object_id);
