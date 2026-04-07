-- SAR Agentic System — Initial Schema Migration
-- Migration: 001_initial_schema
-- Run automatically by Docker on first start, or manually via Alembic.

-- ── Extensions ───────────────────────────────────────────────────────
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS vector;          -- pgvector

-- ── ENUM Types ────────────────────────────────────────────────────────

CREATE TYPE case_status AS ENUM (
    'ALERT_SCORED',
    'TYPOLOGY_CLASSIFIED',
    'L1_TRIAGE',
    'L1_ESCALATED',
    'L1_MITIGATED',
    'L2_INVESTIGATION',
    'L2_RFI_PENDING',
    'L2_COMPLETE',
    'L3_NARRATIVE',
    'L3_QC',
    'L3_APPROVED',
    'FILING_IN_PROGRESS',
    'FILED',
    'POST_FILING_MONITORING',
    'CLOSED_NO_FILE',
    'CLOSED_ARCHIVED'
);

CREATE TYPE sync_point_id AS ENUM ('SP1', 'SP1B', 'SP2', 'SP3', 'SP4', 'SP5');

CREATE TYPE sync_point_status AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED', 'AUTO_COMPLETED');

CREATE TYPE hil_decision AS ENUM (
    'APPROVE_ESCALATE', 'APPROVE_MITIGATE', 'APPROVE_FILE', 'APPROVE_NO_FILE',
    'APPROVE_FILING', 'REQUEST_MORE_INFO', 'OVERRIDE_WITH_NOTES', 'AUTO_APPROVED'
);

CREATE TYPE priority_tier AS ENUM ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW');

CREATE TYPE jurisdiction AS ENUM ('US', 'UK', 'INDIA', 'MULTI');

-- ── Table: cases ──────────────────────────────────────────────────────
CREATE TABLE cases (
    case_id             VARCHAR(36) PRIMARY KEY DEFAULT uuid_generate_v4()::text,
    alert_id            VARCHAR(100) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status              case_status NOT NULL DEFAULT 'ALERT_SCORED',
    priority_tier       priority_tier,
    consolidated_score  NUMERIC(5, 2),
    jurisdiction        jurisdiction,
    sector              VARCHAR(50),                    -- retail, correspondent, investment
    typology            TEXT[],                         -- ['structuring', 'smurfing']
    primary_typology    VARCHAR(100),
    customer_id         VARCHAR(100) NOT NULL,
    account_ids         TEXT[],
    kyc_risk_rating     VARCHAR(10),                    -- LOW, MEDIUM, HIGH
    history_days        INTEGER,                        -- for LSTM cold-start check
    lstm_cold_start     BOOLEAN NOT NULL DEFAULT FALSE,
    gbdt_synthetic_label BOOLEAN NOT NULL DEFAULT TRUE,
    phases_flagged      TEXT[],                         -- ['spatial', 'temporal', 'lstm']
    multi_flag_boost    BOOLEAN NOT NULL DEFAULT FALSE,
    filing_deadline     DATE,
    -- Detection bounds (populated at L2)
    cycle_max_k         INTEGER DEFAULT 6,
    cycle_max_cycles    INTEGER DEFAULT 500,
    cycles_found        INTEGER,
    cycle_bound_approached BOOLEAN,
    -- LSTM early warning
    lstm_watch_entered_at TIMESTAMPTZ,
    lstm_early_warning_lead_days INTEGER,
    -- Case metadata
    raw_alert           JSONB,                          -- original TMS alert
    case_file           JSONB,                          -- L2 investigation output
    narrative_draft     TEXT,
    qc_report           JSONB,
    filing_receipt      JSONB,
    model_versions_at_ingestion  JSONB,
    model_versions_at_filing     JSONB,
    model_version_drift BOOLEAN DEFAULT FALSE,
    notes               TEXT
);

CREATE INDEX idx_cases_status ON cases(status);
CREATE INDEX idx_cases_customer_id ON cases(customer_id);
CREATE INDEX idx_cases_created_at ON cases(created_at);
CREATE INDEX idx_cases_priority ON cases(priority_tier);

-- Auto-update updated_at on any row change
CREATE OR REPLACE FUNCTION update_cases_updated_at()
RETURNS TRIGGER AS $$
BEGIN NEW.updated_at = NOW(); RETURN NEW; END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_cases_updated_at
    BEFORE UPDATE ON cases
    FOR EACH ROW EXECUTE FUNCTION update_cases_updated_at();

-- ── Table: sync_points ────────────────────────────────────────────────
CREATE TABLE sync_points (
    id                  BIGSERIAL PRIMARY KEY,
    case_id             VARCHAR(36) NOT NULL REFERENCES cases(case_id),
    sp_id               sync_point_id NOT NULL,
    status              sync_point_status NOT NULL DEFAULT 'PENDING',
    snapshot_data       JSONB NOT NULL,               -- full case state at this SP
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sla_deadline        TIMESTAMPTZ,                  -- NULL for auto-proceed SPs
    resolved_at         TIMESTAMPTZ,
    resolved_by         VARCHAR(200),                 -- user ID or 'SYSTEM'
    decision            hil_decision,
    override_reason     TEXT,
    hil_token           UUID UNIQUE DEFAULT uuid_generate_v4(),
    CONSTRAINT chk_override_reason CHECK (
        override_reason IS NULL OR length(override_reason) >= 20
    )
);

CREATE INDEX idx_sync_points_case_id ON sync_points(case_id);
CREATE INDEX idx_sync_points_status ON sync_points(status);
CREATE INDEX idx_sync_points_hil_token ON sync_points(hil_token);

-- ── Table: audit_events (APPEND-ONLY — no UPDATE or DELETE) ──────────
CREATE TABLE audit_events (
    id                  BIGSERIAL PRIMARY KEY,
    audit_id            VARCHAR(50) NOT NULL UNIQUE,  -- AUD-{case_id}-{seq}
    case_id             VARCHAR(36),                  -- NULL for system-level events
    event_type          VARCHAR(100) NOT NULL,
    timestamp           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor_type          VARCHAR(20) NOT NULL,          -- AGENT | HUMAN | SYSTEM
    actor_id            VARCHAR(200) NOT NULL,
    agent_name          VARCHAR(100),
    action              TEXT NOT NULL,
    rationale           TEXT,
    previous_state      JSONB,
    new_state           JSONB,
    data                JSONB,
    data_ref            VARCHAR(500)                  -- snap:// reference
);

CREATE INDEX idx_audit_case_id ON audit_events(case_id);
CREATE INDEX idx_audit_event_type ON audit_events(event_type);
CREATE INDEX idx_audit_timestamp ON audit_events(timestamp);

-- Enforce immutability: block all UPDATE and DELETE on audit_events
CREATE OR REPLACE FUNCTION audit_immutability_guard()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only: UPDATE and DELETE are forbidden';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_no_update
    BEFORE UPDATE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_immutability_guard();

CREATE TRIGGER trg_audit_no_delete
    BEFORE DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_immutability_guard();

-- ── Table: model_versions ─────────────────────────────────────────────
CREATE TABLE model_versions (
    id                  BIGSERIAL PRIMARY KEY,
    case_id             VARCHAR(36) NOT NULL REFERENCES cases(case_id),
    captured_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    capture_point       VARCHAR(50) NOT NULL,         -- AT_INGESTION | AT_L2 | AT_FILING
    gbdt_version        VARCHAR(100),
    gbdt_auroc          NUMERIC(6, 4),
    gbdt_trained_on     VARCHAR(50) DEFAULT 'synthetic',
    gnn_version         VARCHAR(100),
    gnn_auroc           NUMERIC(6, 4),
    gnn_trained_on      VARCHAR(50) DEFAULT 'synthetic',
    lstm_version        VARCHAR(100),
    lstm_auroc          NUMERIC(6, 4),
    seq_version         VARCHAR(100),
    seq_auroc           NUMERIC(6, 4),
    ppo_version         VARCHAR(100),
    ppo_retrain_cycles  INTEGER DEFAULT 0,
    raw_headers         JSONB                         -- full X-Model-Version headers
);

CREATE INDEX idx_model_versions_case_id ON model_versions(case_id);

-- ── Table: rfi_records ────────────────────────────────────────────────
CREATE TABLE rfi_records (
    id                  BIGSERIAL PRIMARY KEY,
    rfi_id              VARCHAR(50) NOT NULL UNIQUE,  -- RFI-{case_id}-{seq}
    case_id             VARCHAR(36) NOT NULL REFERENCES cases(case_id),
    rfi_type            VARCHAR(20) NOT NULL,          -- INTERNAL | RESPONDENT | CUSTOMER
    recipient_id        VARCHAR(200) NOT NULL,
    issued_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    deadline            TIMESTAMPTZ NOT NULL,
    response_status     VARCHAR(20) NOT NULL DEFAULT 'PENDING',  -- PENDING|RECEIVED|EXPIRED
    reminder_day5_sent  BOOLEAN DEFAULT FALSE,
    reminder_day8_sent  BOOLEAN DEFAULT FALSE,
    rfi_document        TEXT NOT NULL,                -- The actual RFI text
    response_received_at TIMESTAMPTZ,
    response_text       TEXT,
    response_structured JSONB                         -- parsed response for L2 agent
);

CREATE INDEX idx_rfi_case_id ON rfi_records(case_id);
CREATE INDEX idx_rfi_deadline ON rfi_records(deadline);

-- ── Table: agent_episodes (Episodic Memory) ───────────────────────────
CREATE TABLE agent_episodes (
    id                  BIGSERIAL PRIMARY KEY,
    episode_id          VARCHAR(100) NOT NULL UNIQUE,
    case_id             VARCHAR(36) NOT NULL REFERENCES cases(case_id),
    agent_name          VARCHAR(100) NOT NULL,
    phase               VARCHAR(50) NOT NULL,
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reasoning_trace     JSONB DEFAULT '[]'::jsonb,    -- list of reasoning steps
    tool_calls          JSONB DEFAULT '[]'::jsonb,    -- last N tool call results
    intermediate_notes  TEXT,
    final_output        JSONB,
    status              VARCHAR(20) DEFAULT 'IN_PROGRESS',  -- IN_PROGRESS|COMPLETE|SUSPENDED
    suspension_reason   VARCHAR(200)                  -- e.g. 'RFI_AWAITED', 'SP2_HIL'
);

CREATE INDEX idx_episodes_case_agent ON agent_episodes(case_id, agent_name);
CREATE INDEX idx_episodes_status ON agent_episodes(status);

-- ── Table: sar_narrative_embeddings (Cold Memory — pgvector) ──────────
CREATE TABLE sar_narrative_embeddings (
    id                  BIGSERIAL PRIMARY KEY,
    source_case_id      VARCHAR(36),                  -- reference to source SAR (de-identified)
    jurisdiction        jurisdiction,
    typology            TEXT[],
    summary             TEXT NOT NULL,                -- de-identified case summary
    narrative_excerpt   TEXT,                         -- de-identified narrative excerpt
    outcome             VARCHAR(20),                  -- FILED | NO_FILE
    filing_date         DATE,
    embedding           vector(1536),                 -- Mistral embedding
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_narrative_embed ON sar_narrative_embeddings
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 50);

-- ── Table: regulatory_doc_embeddings (Cold Memory — pgvector) ─────────
CREATE TABLE regulatory_doc_embeddings (
    id                  BIGSERIAL PRIMARY KEY,
    doc_id              VARCHAR(100) NOT NULL UNIQUE,
    jurisdiction        jurisdiction,
    source              VARCHAR(200) NOT NULL,         -- 'FinCEN SAR Activity Review 2024'
    doc_type            VARCHAR(50),                   -- GUIDANCE | TYPOLOGY | FORM
    effective_date      DATE,
    expires_date        DATE,
    chunk_index         INTEGER NOT NULL DEFAULT 0,    -- for chunked documents
    chunk_text          TEXT NOT NULL,
    embedding           vector(1536),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_reviewed_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_regulatory_embed ON regulatory_doc_embeddings
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 20);

-- ── Table: lstm_watch_list ────────────────────────────────────────────
CREATE TABLE lstm_watch_list (
    id                  BIGSERIAL PRIMARY KEY,
    account_id          VARCHAR(100) NOT NULL,
    customer_id         VARCHAR(100) NOT NULL,
    entered_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at          TIMESTAMPTZ NOT NULL,          -- entered_at + 30 days
    last_scored_at      TIMESTAMPTZ,
    lstm_score          NUMERIC(5, 4),                 -- last /predict/links score
    consolidated_score  NUMERIC(5, 2),
    status              VARCHAR(20) DEFAULT 'ACTIVE',  -- ACTIVE | PROMOTED | EXPIRED
    promoted_case_id    VARCHAR(36),
    lead_days           INTEGER                        -- days from watch entry to promotion
);

CREATE UNIQUE INDEX idx_watch_account_active ON lstm_watch_list(account_id)
    WHERE status = 'ACTIVE';

-- ── Helper view: pending_hil_requests ────────────────────────────────
CREATE VIEW pending_hil_requests AS
    SELECT
        sp.id,
        sp.case_id,
        sp.sp_id,
        sp.hil_token,
        sp.created_at,
        sp.sla_deadline,
        EXTRACT(EPOCH FROM (sp.sla_deadline - NOW())) / 3600 AS hours_remaining,
        c.priority_tier,
        c.consolidated_score,
        c.typology,
        c.customer_id,
        c.status AS case_status
    FROM sync_points sp
    JOIN cases c ON c.case_id = sp.case_id
    WHERE sp.status = 'PENDING'
    ORDER BY sp.sla_deadline ASC NULLS LAST;

-- ── Helper view: overdue_hil_requests ────────────────────────────────
CREATE VIEW overdue_hil_requests AS
    SELECT * FROM pending_hil_requests
    WHERE sla_deadline < NOW() AND sla_deadline IS NOT NULL;
