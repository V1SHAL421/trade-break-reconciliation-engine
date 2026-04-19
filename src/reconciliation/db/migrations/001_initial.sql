-- ============================================================
-- Trade Break Reconciliation Engine — Initial Schema
-- ============================================================
-- Design notes:
--   - audit_events is INSERT-only (enforced by app-layer policy)
--   - idempotency_key on workflow_runs has a UNIQUE constraint
--   - All timestamps are TIMESTAMPTZ (UTC)
-- ============================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";  -- for gen_random_uuid()

-- ----------------------------------------
-- Canonical Trades
-- ----------------------------------------
CREATE TABLE canonical_trades (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trade_id         VARCHAR(128)    NOT NULL,
    internal_id      VARCHAR(128)    UNIQUE NOT NULL,   -- deterministic hash(source+trade_id)
    source           VARCHAR(64)     NOT NULL,
    instrument       VARCHAR(64)     NOT NULL,
    side             VARCHAR(8)      NOT NULL,
    quantity         NUMERIC(24, 8)  NOT NULL,
    price            NUMERIC(24, 8)  NOT NULL,
    currency         VARCHAR(8)      NOT NULL,
    trade_date       TIMESTAMPTZ     NOT NULL,
    settlement_date  TIMESTAMPTZ,
    counterparty     VARCHAR(128),
    trader_id        VARCHAR(64),
    venue            VARCHAR(64),
    status           VARCHAR(32)     NOT NULL DEFAULT 'NEW',
    raw_payload      JSONB           NOT NULL DEFAULT '{}',
    ingested_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    workflow_run_id  UUID            NOT NULL
);

CREATE INDEX idx_trades_instrument    ON canonical_trades (instrument);
CREATE INDEX idx_trades_trade_id      ON canonical_trades (trade_id);
CREATE INDEX idx_trades_source        ON canonical_trades (source);
CREATE INDEX idx_trades_trade_date    ON canonical_trades (trade_date);
CREATE INDEX idx_trades_workflow      ON canonical_trades (workflow_run_id);

-- ----------------------------------------
-- Match Results
-- ----------------------------------------
CREATE TABLE match_results (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trade_id_a        VARCHAR(128)    NOT NULL,
    trade_id_b        VARCHAR(128),
    status            VARCHAR(32)     NOT NULL,   -- matched | partial | unmatched
    score             NUMERIC(5, 4),
    matched_fields    TEXT[],
    mismatched_fields TEXT[],
    workflow_run_id   UUID            NOT NULL,
    created_at        TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_match_results_workflow ON match_results (workflow_run_id);
CREATE INDEX idx_match_results_status   ON match_results (status);

-- ----------------------------------------
-- Trade Breaks
-- ----------------------------------------
CREATE TABLE trade_breaks (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    break_id            VARCHAR(128)    UNIQUE NOT NULL,
    break_type          VARCHAR(64)     NOT NULL,
    severity            VARCHAR(32)     NOT NULL,
    internal_trade_id   VARCHAR(128),
    external_trade_id   VARCHAR(128),
    source_a            VARCHAR(64)     NOT NULL,
    source_b            VARCHAR(64)     NOT NULL,
    field_name          VARCHAR(128),
    value_a             TEXT,
    value_b             TEXT,
    delta               NUMERIC(24, 8),
    delta_pct           NUMERIC(12, 6),
    detected_at         TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    workflow_run_id     UUID            NOT NULL,
    status              VARCHAR(32)     NOT NULL DEFAULT 'OPEN',
    resolution_notes    TEXT
);

CREATE INDEX idx_breaks_workflow ON trade_breaks (workflow_run_id);
CREATE INDEX idx_breaks_status   ON trade_breaks (status);
CREATE INDEX idx_breaks_type     ON trade_breaks (break_type);
CREATE INDEX idx_breaks_severity ON trade_breaks (severity);

-- ----------------------------------------
-- Workflow Runs
-- ----------------------------------------
CREATE TABLE workflow_runs (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id           VARCHAR(128)   UNIQUE NOT NULL,
    triggered_by     VARCHAR(64)    NOT NULL,
    source_a         VARCHAR(64)    NOT NULL,
    source_b         VARCHAR(64)    NOT NULL,
    status           VARCHAR(32)    NOT NULL DEFAULT 'PENDING',
    steps            JSONB          NOT NULL DEFAULT '[]',
    idempotency_key  VARCHAR(256)   UNIQUE NOT NULL,   -- prevents duplicate runs at DB level
    trade_count_a    INTEGER        NOT NULL DEFAULT 0,
    trade_count_b    INTEGER        NOT NULL DEFAULT 0,
    matched_count    INTEGER        NOT NULL DEFAULT 0,
    break_count      INTEGER        NOT NULL DEFAULT 0,
    metadata         JSONB          NOT NULL DEFAULT '{}',
    created_at       TIMESTAMPTZ    NOT NULL DEFAULT NOW(),
    completed_at     TIMESTAMPTZ
);

CREATE INDEX idx_workflow_runs_status     ON workflow_runs (status);
CREATE INDEX idx_workflow_runs_created_at ON workflow_runs (created_at DESC);

-- ----------------------------------------
-- Reasoning Results (LLM output — immutable after insert)
-- ----------------------------------------
CREATE TABLE reasoning_results (
    id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    break_id                    VARCHAR(128)    NOT NULL REFERENCES trade_breaks(break_id),
    workflow_run_id             UUID            NOT NULL,
    explanation                 TEXT            NOT NULL,
    root_cause_category         VARCHAR(128)    NOT NULL,
    confidence                  NUMERIC(5, 4)   NOT NULL,
    suggested_fixes             JSONB           NOT NULL DEFAULT '[]',
    requires_human_review       BOOLEAN         NOT NULL,
    auto_resolvable             BOOLEAN         NOT NULL,
    model_version               VARCHAR(64)     NOT NULL,
    raw_anthropic_response_id   VARCHAR(128)    NOT NULL,
    input_tokens                INTEGER         NOT NULL,
    output_tokens               INTEGER         NOT NULL,
    reasoning_timestamp         TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_reasoning_break    ON reasoning_results (break_id);
CREATE INDEX idx_reasoning_workflow ON reasoning_results (workflow_run_id);

-- ----------------------------------------
-- HITL Reviews
-- ----------------------------------------
CREATE TABLE hitl_reviews (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    review_id        VARCHAR(128)   UNIQUE NOT NULL,
    break_id         VARCHAR(128)   NOT NULL REFERENCES trade_breaks(break_id),
    workflow_run_id  UUID           NOT NULL,
    agent_decision   JSONB          NOT NULL,
    assigned_to      VARCHAR(128),
    status           VARCHAR(32)    NOT NULL DEFAULT 'PENDING',
    created_at       TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_reviews_status      ON hitl_reviews (status);
CREATE INDEX idx_reviews_break       ON hitl_reviews (break_id);
CREATE INDEX idx_reviews_workflow    ON hitl_reviews (workflow_run_id);
CREATE INDEX idx_reviews_assigned_to ON hitl_reviews (assigned_to);

-- ----------------------------------------
-- HITL Decisions (full history — never deleted)
-- ----------------------------------------
CREATE TABLE hitl_decisions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    review_id       VARCHAR(128)   NOT NULL REFERENCES hitl_reviews(review_id),
    action          VARCHAR(32)    NOT NULL,
    reviewer_id     VARCHAR(128)   NOT NULL,
    override_value  TEXT,
    notes           TEXT,
    decided_at      TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_decisions_review    ON hitl_decisions (review_id);
CREATE INDEX idx_decisions_reviewer  ON hitl_decisions (reviewer_id);

-- ----------------------------------------
-- Audit Events (append-only — never UPDATE or DELETE)
-- ----------------------------------------
CREATE TABLE audit_events (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id         VARCHAR(128)   UNIQUE NOT NULL,
    event_type       VARCHAR(64)    NOT NULL,
    workflow_run_id  UUID,
    entity_type      VARCHAR(64),
    entity_id        VARCHAR(128),
    actor            VARCHAR(128),
    payload          JSONB          NOT NULL DEFAULT '{}',
    model_version    VARCHAR(64),
    duration_ms      INTEGER,
    timestamp        TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_type       ON audit_events (event_type);
CREATE INDEX idx_audit_workflow   ON audit_events (workflow_run_id);
CREATE INDEX idx_audit_entity     ON audit_events (entity_type, entity_id);
CREATE INDEX idx_audit_timestamp  ON audit_events (timestamp DESC);

-- Row-level security: the app user may only INSERT, never UPDATE/DELETE audit events.
-- In production, enforce via:
--   REVOKE UPDATE, DELETE ON audit_events FROM app_user;
