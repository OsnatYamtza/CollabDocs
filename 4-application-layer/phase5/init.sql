CREATE TABLE users (
    id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    email          TEXT        NOT NULL UNIQUE,
    password_hash  TEXT        NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE documents (
    id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id    UUID        REFERENCES users(id),
    title       TEXT        NOT NULL,
    content     TEXT        NOT NULL DEFAULT '',
    version     INTEGER     NOT NULL DEFAULT 1,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The list query filters by owner and sorts by last update
CREATE INDEX documents_owner_updated_idx ON documents (owner_id, updated_at DESC);

-- Phase 4: sharing. The owner is not stored here (documents.owner_id)
CREATE TABLE collaborators (
    document_id  UUID NOT NULL REFERENCES documents(id),
    user_id      UUID NOT NULL REFERENCES users(id),
    level        TEXT NOT NULL CHECK (level IN ('editor', 'viewer')),
    PRIMARY KEY (document_id, user_id)
);
-- The list query finds documents shared with a user
CREATE INDEX collaborators_user_idx ON collaborators (user_id);

-- Phase 4: version history. One row per save; never updated or deleted
CREATE TABLE versions (
    document_id    UUID        NOT NULL REFERENCES documents(id),
    number         INTEGER     NOT NULL,
    title          TEXT        NOT NULL,
    content        TEXT        NOT NULL,
    saved_by       UUID        REFERENCES users(id),
    saved_at       TIMESTAMPTZ NOT NULL,
    restored_from  INTEGER,
    PRIMARY KEY (document_id, number)
);
