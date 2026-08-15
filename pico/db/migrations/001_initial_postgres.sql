DO $$
BEGIN
    IF current_database() <> 'pico' THEN
        RAISE EXCEPTION 'Refusing to run Pico migration against database %', current_database();
    END IF;
END
$$;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO schema_version (version, name)
VALUES (1, 'initial-postgres-memory-schema')
ON CONFLICT (version) DO NOTHING;

CREATE TABLE IF NOT EXISTS memory_items (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_fingerprint TEXT NOT NULL,
    session_id TEXT NULL,
    memory_type TEXT NOT NULL,
    content TEXT NOT NULL,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_path TEXT NULL,
    topic TEXT NULL,
    content_hash TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_memory_items_workspace
    ON memory_items (workspace_fingerprint);

CREATE INDEX IF NOT EXISTS idx_memory_items_workspace_type
    ON memory_items (workspace_fingerprint, memory_type);

CREATE INDEX IF NOT EXISTS idx_memory_items_workspace_active
    ON memory_items (workspace_fingerprint, is_active);

CREATE INDEX IF NOT EXISTS idx_memory_items_session
    ON memory_items (session_id);

CREATE INDEX IF NOT EXISTS idx_memory_items_created_at
    ON memory_items (created_at);

CREATE INDEX IF NOT EXISTS idx_memory_items_content_hash
    ON memory_items (content_hash);

CREATE TABLE IF NOT EXISTS memory_embeddings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    memory_id BIGINT NOT NULL REFERENCES memory_items(id) ON DELETE CASCADE,
    embedding vector NOT NULL,
    embedding_model TEXT NOT NULL,
    embedding_version TEXT NOT NULL,
    embedding_dimension INTEGER NOT NULL CHECK (embedding_dimension > 0),
    content_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_memory_embeddings_model_version_hash UNIQUE (
        memory_id,
        embedding_model,
        embedding_version,
        content_hash
    )
);

CREATE INDEX IF NOT EXISTS idx_memory_embeddings_memory_id
    ON memory_embeddings (memory_id);

CREATE INDEX IF NOT EXISTS idx_memory_embeddings_is_active
    ON memory_embeddings (is_active);

CREATE INDEX IF NOT EXISTS idx_memory_embeddings_model
    ON memory_embeddings (embedding_model);
