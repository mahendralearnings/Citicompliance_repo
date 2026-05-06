-- CitiCompli PostgreSQL schema
-- Run on first container start via docker-entrypoint-initdb.d

-- ─── Extensions ──────────────────────────────────────────────────────────────
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─── Regulations table (source documents) ────────────────────────────────────
CREATE TABLE IF NOT EXISTS regulations (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    reg_id          TEXT UNIQUE NOT NULL,           -- e.g. "FED-2025-CAP-047"
    title           TEXT NOT NULL,
    source          TEXT NOT NULL,                  -- RBI | FED | ECB | BIS
    jurisdiction    TEXT NOT NULL,
    effective_date  DATE,
    status          TEXT DEFAULT 'active',          -- active | superseded | draft
    full_text       TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Policy chunks (vector store for semantic search) ────────────────────────
CREATE TABLE IF NOT EXISTS policy_chunks (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    policy_id       TEXT NOT NULL,
    policy_title    TEXT NOT NULL,
    owner_team      TEXT,
    chunk_index     INT NOT NULL,
    chunk_text      TEXT NOT NULL,
    embedding       VECTOR(1536),                   -- Bedrock Titan / OpenAI dim
    token_count     INT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─── HNSW index for fast ANN search ──────────────────────────────────────────
CREATE INDEX IF NOT EXISTS policy_chunks_embedding_hnsw
    ON policy_chunks
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- ─── Compliance analyses (persistent agent outputs) ──────────────────────────
CREATE TABLE IF NOT EXISTS compliance_analyses (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    reg_id          TEXT NOT NULL REFERENCES regulations(reg_id),
    status          TEXT DEFAULT 'pending',  -- pending | running | complete | failed
    affected_policies   JSONB,
    gap_report          JSONB,
    sop_drafts          JSONB,
    confidence_score    FLOAT,
    agent_trace_url     TEXT,                -- LangSmith trace URL
    step_fn_exec_arn    TEXT,                -- Step Functions execution ARN
    created_by      TEXT NOT NULL,
    approved_by     TEXT,
    approved_at     TIMESTAMPTZ,
    filed_at        TIMESTAMPTZ,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─── LangGraph checkpoint store ──────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS agent_checkpoints (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    analysis_id     UUID REFERENCES compliance_analyses(id),
    thread_id       TEXT NOT NULL,
    checkpoint_ns   TEXT DEFAULT '',
    checkpoint_id   TEXT NOT NULL,
    checkpoint_data JSONB NOT NULL,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (thread_id, checkpoint_ns, checkpoint_id)
);

CREATE INDEX IF NOT EXISTS agent_checkpoints_thread_idx
    ON agent_checkpoints (thread_id, checkpoint_ns);

-- ─── Audit log (immutable — Responsible AI requirement) ──────────────────────
CREATE TABLE IF NOT EXISTS audit_log (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    analysis_id     UUID REFERENCES compliance_analyses(id),
    actor           TEXT NOT NULL,
    action          TEXT NOT NULL,          -- CREATED | APPROVED | FILED | OVERRIDDEN
    details         JSONB,
    justification   TEXT,                   -- required for OVERRIDDEN actions
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Users / RBAC ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email           TEXT UNIQUE NOT NULL,
    hashed_password TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('compliance_officer', 'analyst', 'auditor', 'viewer')),
    is_active       BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Seed a default compliance officer for dev
INSERT INTO users (email, hashed_password, role)
VALUES (
    'officer@citicompli.dev',
    '$2b$12$cjjfOl91de8CMK2EXbmKLe8sAx3KIXknHYSIf/55LRn4DtnEMGO1q',
    'compliance_officer'
) ON CONFLICT (email) DO UPDATE
SET
    hashed_password = EXCLUDED.hashed_password,
    role = EXCLUDED.role,
    is_active = TRUE;
