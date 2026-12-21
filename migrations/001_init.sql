-- ─────────────────────────────────────────────────────────────────────────────
-- RAG-over-SQL  |  Postgres / pgvector schema
-- Run once on first boot (docker-entrypoint-initdb.d picks this up automatically)
-- ─────────────────────────────────────────────────────────────────────────────

CREATE EXTENSION IF NOT EXISTS vector;

-- ── Schema embeddings ────────────────────────────────────────────────────────
-- One row per table-level object or column-level object crawled from SQL Server.
CREATE TABLE IF NOT EXISTS schema_embeddings (
    id              SERIAL PRIMARY KEY,
    object_type     VARCHAR(10)  NOT NULL CHECK (object_type IN ('table', 'column')),
    table_name      VARCHAR(255) NOT NULL,
    column_name     VARCHAR(255),                   -- NULL for table-level rows
    data_type       VARCHAR(100),
    is_nullable     BOOLEAN,
    is_pk           BOOLEAN DEFAULT FALSE,
    is_fk           BOOLEAN DEFAULT FALSE,
    fk_references   VARCHAR(512),                   -- "other_table.other_col"
    row_count_est   BIGINT,                         -- approximate row count
    description     TEXT,                           -- human/LLM-generated description
    content         TEXT        NOT NULL,           -- text fed into the embedder
    embedding       VECTOR(1536),
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_schema_emb_unique
    ON schema_embeddings (table_name, COALESCE(column_name, ''));

CREATE INDEX IF NOT EXISTS idx_schema_emb_vector
    ON schema_embeddings USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 50);

CREATE INDEX IF NOT EXISTS idx_schema_emb_table
    ON schema_embeddings (table_name);

-- ── Few-shot query library ────────────────────────────────────────────────────
-- Each row is one NL→SQL example pair.
CREATE TABLE IF NOT EXISTS fewshot_pairs (
    id              SERIAL PRIMARY KEY,
    nl_question     TEXT        NOT NULL,
    sql_query       TEXT        NOT NULL,
    tags            TEXT[],                         -- e.g. ARRAY['revenue','finance']
    source          VARCHAR(50) DEFAULT 'manual',   -- 'manual' | 'feedback'
    verified        BOOLEAN     DEFAULT TRUE,
    embedding       VECTOR(1536),
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_fewshot_emb_vector
    ON fewshot_pairs USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 20);

-- ── Query audit log ───────────────────────────────────────────────────────────
-- Every request is logged for debugging and fine-tuning.
CREATE TABLE IF NOT EXISTS query_log (
    id              SERIAL PRIMARY KEY,
    session_id      UUID,
    user_prompt     TEXT        NOT NULL,
    generated_sql   TEXT,
    validated_sql   TEXT,
    output_type     VARCHAR(10),                    -- 'text'|'chart'|'table'|'excel'
    row_count       INT,
    latency_ms      INT,
    error           TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
