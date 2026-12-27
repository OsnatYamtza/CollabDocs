-- Upgrades an existing Phase 2/3 database to Phase 4. Safe to run more than once.
CREATE TABLE IF NOT EXISTS collaborators (
    document_id  UUID NOT NULL REFERENCES documents(id),
    user_id      UUID NOT NULL REFERENCES users(id),
    level        TEXT NOT NULL CHECK (level IN ('editor', 'viewer')),
    PRIMARY KEY (document_id, user_id)
);
CREATE INDEX IF NOT EXISTS collaborators_user_idx ON collaborators (user_id);

CREATE TABLE IF NOT EXISTS versions (
    document_id    UUID        NOT NULL REFERENCES documents(id),
    number         INTEGER     NOT NULL,
    title          TEXT        NOT NULL,
    content        TEXT        NOT NULL,
    saved_by       UUID        REFERENCES users(id),
    saved_at       TIMESTAMPTZ NOT NULL,
    restored_from  INTEGER,
    PRIMARY KEY (document_id, number)
);

-- Every existing document starts its history with its current state
INSERT INTO versions (document_id, number, title, content, saved_by, saved_at)
SELECT id, version, title, content, owner_id, updated_at FROM documents
ON CONFLICT DO NOTHING;
