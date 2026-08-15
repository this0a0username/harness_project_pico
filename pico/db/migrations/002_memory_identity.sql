DO $$
BEGIN
    IF current_database() <> 'pico' THEN
        RAISE EXCEPTION 'Refusing to run Pico migration against database %', current_database();
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_name = 'memory_items'
          AND column_name = 'memory_key'
    ) THEN
        IF (SELECT COUNT(*) FROM memory_items) > 0 THEN
            RAISE EXCEPTION 'memory_items contains rows; memory_key backfill requires an explicit migration plan';
        END IF;
        ALTER TABLE memory_items
            ADD COLUMN memory_key TEXT NOT NULL;
    END IF;
END
$$;

ALTER TABLE memory_items
    ALTER COLUMN memory_key SET NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_memory_items_stable_identity
    ON memory_items (workspace_fingerprint, memory_type, memory_key);

INSERT INTO schema_version (version, name)
VALUES (2, 'memory-identity-key')
ON CONFLICT (version) DO NOTHING;
