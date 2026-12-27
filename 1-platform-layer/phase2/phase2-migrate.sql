-- Upgrades an existing Phase 1 database to Phase 2. Safe to run more than once.
-- Phase 1 documents keep owner_id = NULL, so no user sees them; they are not deleted.
CREATE TABLE IF NOT EXISTS users (
    id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    email          TEXT        NOT NULL UNIQUE,
    password_hash  TEXT        NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE documents ADD COLUMN IF NOT EXISTS owner_id UUID REFERENCES users(id);

DROP INDEX IF EXISTS documents_updated_at_idx;
CREATE INDEX IF NOT EXISTS documents_owner_updated_idx ON documents (owner_id, updated_at DESC);
