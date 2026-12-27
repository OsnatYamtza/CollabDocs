# CollabDocs Phase 4 — Spec

Phase 4 adds a pure domain layer that holds the business rules, and on top of it ships document sharing
and version history. The reasons behind every choice below are in `phase4-decisions.md`.
Build exactly what this spec describes; do not add anything from the Out of scope list.
Everything in `phase1-spec.md`, `phase2-spec.md`, and `phase3-spec.md` still applies unless this spec changes it.

## 0. Ground rules

1. **Existing behavior stays** for everything sharing does not change: every Phase 1–3 status code, JSON body,
   header, and Socket.IO event stays the same. A user with no access to a document still gets `404`, exactly as before.
2. **Additions only to responses:** document JSON and list items gain one field, `access` (section 6).
3. **Prior tests:** update a Phase 1–3 test only where sharing legitimately changes the rule it checks, and record
   every such change in `PROGRESS.md` (file, test, why). Never skip or delete a test. New full-stack tests go in a new file.
4. **Same infrastructure:** no new container, no new library in the running stack. Same pinned versions.

## 1. Technology stack

| Component | Choice | Change from Phase 3 |
|---|---|---|
| Domain layer | Plain Python classes in `collabdocs/domain/`, standard library only (`dataclasses`, `enum`, `datetime`, `typing`) | new |
| Domain tests | pytest, plain values only | new |
| Everything else | as in Phase 3 | — |

## 2. File layout

```
architecture_project/
├── phase4-decisions.md                 # existing
├── phase4-spec.md                      # this file
├── init.sql                            # changed — adds collaborators and versions tables
├── phase4-migrate.sql                  # new — upgrades a Phase 3 database
├── README.md                           # changed — migration command, domain test command
├── collabdocs/
│   ├── domain/                         # new — pure, imports only the standard library and itself
│   │   ├── __init__.py
│   │   ├── access_level.py             # AccessLevel
│   │   ├── collaborator.py             # Collaborator
│   │   ├── version.py                  # Version
│   │   ├── events.py                   # domain events
│   │   ├── errors.py                   # domain errors
│   │   └── document.py                 # Document (aggregate root)
│   ├── errors.py                       # changed — adds ForbiddenError (403)
│   ├── middleware.py                   # changed — maps domain errors to HTTP (section 5)
│   ├── repositories.py                 # changed — DocumentRepository works with domain objects (section 4)
│   ├── postgres_repositories.py        # changed
│   ├── memory_repositories.py          # changed
│   ├── routes.py                       # changed — calls domain methods; new sharing and version routes
│   └── (all other files unchanged)
├── public/
│   ├── index.html                      # changed — shows shared documents and their access level
│   └── editor.html                     # changed — share panel, version history panel, read-only for viewers
└── tests/
    ├── test_sharing.py                 # new — full-stack sharing, versions, two users editing live
    ├── Dockerfile                      # changed — also runs test_sharing.py
    └── unit/
        ├── domain/                     # new
        │   ├── test_document.py
        │   ├── test_permissions.py
        │   └── test_versions.py
        ├── test_imports.py             # changed — adds the domain purity check
        ├── test_memory_repositories.py # changed — new repository interface
        └── test_routes.py              # changed — sharing and version routes
```

## 3. Domain layer (`collabdocs/domain/`)

No file in this folder imports Flask, psycopg, Socket.IO, bcrypt, jwt, prometheus_client, `uuid`, or any
`collabdocs` module outside `domain/`. Ids and the current time are passed in as plain values.

### `access_level.py`

```python
class AccessLevel(str, Enum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"
```

### `collaborator.py` — value object

```python
@dataclass(frozen=True)
class Collaborator:
    user_id: str
    level: AccessLevel          # EDITOR or VIEWER only
```

### `version.py` — immutable entity

```python
@dataclass(frozen=True)
class Version:
    document_id: str
    number: int                 # equals the document's version number after that save
    title: str
    content: str
    saved_by: str               # user id
    saved_at: datetime
    restored_from: int | None = None   # set only on a version created by restore
```

### `events.py`

Frozen dataclasses, each with `document_id`, `user_id`, and `occurred_at`, plus:

| Event | Extra fields |
|---|---|
| `DocumentCreated` | `title` |
| `DocumentEdited` | `version` |
| `DocumentShared` | `target_user_id`, `level` |
| `AccessRevoked` | `target_user_id` |
| `VersionRestored` | `version`, `restored_from` |

### `errors.py`

| Error | Raised when | Message |
|---|---|---|
| `DomainError` | base class | — |
| `InvalidTitle` | title empty after trimming / 200 characters or longer | `title is required` / `title must be shorter than 200 characters` |
| `InvalidContent` | content is `None` or not a string | `content is required` |
| `PermissionDenied` | the user's level does not allow the operation | `you do not have permission to do this` |
| `VersionConflict` | `base_version` is not the current version | `document was changed by someone else` |
| `InvalidShare` | sharing with the owner / granting `OWNER` | `the owner cannot be a collaborator` / `access must be editor or viewer` |
| `CollaboratorNotFound` | revoking a user who is not a collaborator | `collaborator not found` |
| `VersionNotFound` | restoring a version of another document | `version not found` |

### `document.py` — aggregate root

```python
class Document:
    def __init__(self, id, owner_id, title, content="", version=1,
                 collaborators=(), created_at=None, updated_at=None): ...
        # validates the title (InvalidTitle); stores collaborators as {user_id: Collaborator}

    @classmethod
    def create(cls, id, owner_id, title, now) -> tuple["Document", Version]: ...
        # version 1 with empty content; records DocumentCreated

    # --- the only permission questions in the system (FR4) ---
    def level_of(self, user_id) -> AccessLevel | None: ...
    def can_read(self, user_id) -> bool: ...      # owner, editor, viewer
    def can_edit(self, user_id) -> bool: ...      # owner, editor
    def can_restore(self, user_id) -> bool: ...   # owner, editor
    def can_share(self, user_id) -> bool: ...     # owner only

    # --- behavior ---
    def edit(self, user_id, content, base_version, now) -> Version: ...
    def share(self, by, target_user_id, level, now) -> None: ...
    def revoke(self, by, target_user_id, now) -> None: ...
    def restore(self, by, version: Version, now) -> Version: ...

    @property
    def collaborators(self) -> list[Collaborator]: ...
    def pull_events(self) -> list: ...            # returns the recorded events and clears them
```

Rules, in the order each method checks them:

| Method | Rules |
|---|---|
| `edit` | `can_edit` else `PermissionDenied`; content is a string else `InvalidContent`; `base_version == version` else `VersionConflict`. Then content changes, `version += 1`, `updated_at = now`; returns the new `Version`; records `DocumentEdited` |
| `share` | `can_share(by)` else `PermissionDenied`; `level` is `EDITOR` or `VIEWER` else `InvalidShare`; target is not the owner else `InvalidShare`. An existing collaborator's level is replaced. Records `DocumentShared` |
| `revoke` | `can_share(by)` else `PermissionDenied`; target is a collaborator else `CollaboratorNotFound`. Records `AccessRevoked` |
| `restore` | `can_restore(by)` else `PermissionDenied`; `version.document_id == id` else `VersionNotFound`. No base-version check. Content becomes the old version's content, `version += 1`; returns a new `Version` with `restored_from` = the old number; records `VersionRestored` |

Events are recorded on the document and returned by `pull_events()`. Route handlers call `pull_events()`
after a successful save and discard the result (Phase 5 consumes them).

## 4. Storage

### Schema (added to `init.sql`, and in `phase4-migrate.sql` with `IF NOT EXISTS`)

```sql
CREATE TABLE collaborators (
    document_id  UUID NOT NULL REFERENCES documents(id),
    user_id      UUID NOT NULL REFERENCES users(id),
    level        TEXT NOT NULL CHECK (level IN ('editor', 'viewer')),
    PRIMARY KEY (document_id, user_id)
);
CREATE INDEX collaborators_user_idx ON collaborators (user_id);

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
```

`phase4-migrate.sql` also inserts one version for each existing document's current state
(`number = version`, `saved_by = owner_id`, `saved_at = updated_at`), so every document has a history from the upgrade on.
It is safe to run more than once (`ON CONFLICT DO NOTHING`).

### `repositories.py` — `DocumentRepository` (pure CRUD; no permission checks)

```python
class DocumentRepository(Protocol):
    def list_for_user(self, user_id: str) -> list[dict]: ...
        # documents the user owns or collaborates on: {id, title, updated_at, access}, newest updated first
    def get(self, doc_id: str) -> Document | None: ...                    # with its collaborators
    def add(self, document: Document, first_version: Version) -> None: ...
    def save_content(self, document: Document, version: Version, expected_version: int) -> bool: ...
        # one transaction: update the document only if the stored version equals expected_version,
        # then insert the version; False (and nothing written) if the stored version differs
    def save_collaborators(self, document: Document) -> None: ...        # replaces the stored set
    def list_versions(self, doc_id: str) -> list[Version]: ...           # newest first; content = ""
    def get_version(self, doc_id: str, number: int) -> Version | None: ...
    def ping(self) -> None: ...
```

- `UserRepository` is unchanged; sharing looks the target up with `get_by_email`.
- The repository builds `Document` and `Version` objects from rows and back. It does not decide who may do what.
- `save_content` keeps the Phase 1 guarantee for two instances: the domain check runs in memory, and the
  conditional `UPDATE ... WHERE version = expected` makes the save atomic in the database.
- `list_versions` does not load content (performance first); `get_version` does.
- The memory implementation follows the same rules, with the `fail` flag as in Phase 3.

## 5. Errors and middleware

- `errors.py` adds `ForbiddenError(message)` → `403 {"error": message}`.
- `middleware.py` maps domain errors once, next to the existing `AppError` mapping:

| Domain error | Status |
|---|---|
| `InvalidTitle`, `InvalidContent`, `InvalidShare` | 400 |
| `PermissionDenied` | 403 |
| `CollaboratorNotFound`, `VersionNotFound` | 404 |
| `VersionConflict` | 409 |

Body: `{"error": message}`. For a conflict on save, the route handler catches `VersionConflict` and raises
`ConflictError(message, current=...)` so the body keeps the Phase 1 `current` field.

### No access versus not allowed

- A user who cannot **read** the document gets `404 document not found`, for every route, as in Phases 1–3
  (another user's document looks exactly like a missing one). The handler asks `document.can_read(user_id)`.
- A user who can read but is not allowed the operation gets `403` from `PermissionDenied`.

## 6. API

### Changed

| Route | Change |
|---|---|
| `GET /api/documents` | Lists documents the user owns **or** collaborates on. Each item adds `access`: `owner`, `editor`, or `viewer` |
| `POST /api/documents` | Builds the document with `Document.create` (id from `uuid4()` in the handler). Response adds `access: "owner"` |
| `GET /api/documents/<id>` | Allowed for any level. Response adds `access` |
| `PUT /api/documents/<id>` | Calls `document.edit`, then `save_content`. If `save_content` returns `False`, reload and return `409` with `current`. Viewer → `403` |

The `version must be an integer` check stays in the handler (input validation is Phase 5).
After every successful save or restore: `realtime.broadcast_document(doc)`, as in Phase 3.

### New

| Route | Who | Body | Success | Errors |
|---|---|---|---|---|
| `GET /api/documents/<id>/collaborators` | any level | — | `200 {"owner": {userId, email}, "collaborators": [{userId, email, access}]}` | 404 no access |
| `PUT /api/documents/<id>/collaborators` | owner | `{"email": ..., "access": "editor" \| "viewer"}` | `200`, same body as GET | 404 no access or `user not found`; 403 not owner; 400 owner's email or bad access |
| `DELETE /api/documents/<id>/collaborators/<user_id>` | owner | — | `204` | 404 no access or `collaborator not found`; 403 not owner |
| `GET /api/documents/<id>/versions` | any level | — | `200 [{number, savedBy: {userId, email}, savedAt, restoredFrom}]`, newest first | 404 no access |
| `GET /api/documents/<id>/versions/<n>` | any level | — | `200 {number, title, content, savedBy, savedAt, restoredFrom}` | 404 no access or `version not found` |
| `POST /api/documents/<id>/versions/<n>/restore` | owner, editor | — | `200` document JSON (new version) | 404 no access or `version not found`; 403 viewer; 409 if a save happened at the same moment |

All new routes are under `/api/documents`, so the existing token check covers them.

### Real-time

`can_join(user_id, doc_id)` becomes "the document exists and `document.can_read(user_id)`". Collaborators join
the same room `doc:<id>` and receive `document_updated` for edits and restores by anyone. No new event.

## 7. Frontend

- **List page:** shows owned and shared documents. Shared ones show the access level next to the title.
- **Editor, owner:** a share panel: an email field, an editor/viewer selector, a Share button, and the current
  collaborators, each with a Remove button.
- **Editor, viewer:** the text area is read-only, autosave is off, and the page still updates live.
- **Editor, all levels:** a History panel lists versions (number, who, when, "restored from N").
  Clicking one shows its content read-only. Owners and editors see a Restore button on it.
- The Phase 2 conflict bar and live updates behave as before.

## 8. Tests

| Tests | Command | Needs |
|---|---|---|
| Unit, including domain | `docker compose --profile test run --rm unit` | nothing |
| Domain only (NFR3) | `docker compose --profile test run --rm unit pytest -q tests/unit/domain` | nothing |
| API, real-time, sharing | `docker compose --profile test run --rm tests` | running stack |
| Recreate, monitoring, load | as in Phase 3 | running stack |

### Domain tests (`tests/unit/domain/`) — plain values only, no fixtures, no Flask, no repositories

| File | Covers |
|---|---|
| `test_document.py` | empty title, whitespace title, 200-character title → `InvalidTitle`; 199 characters is fine; `create` gives version 1 and a `DocumentCreated` event; `edit` increments the version, returns a `Version`, records `DocumentEdited`; stale `base_version` → `VersionConflict`; `None` content → `InvalidContent`; `pull_events` clears |
| `test_permissions.py` | the full table, parametrized: every level (owner, editor, viewer, stranger) × every operation (read, edit, restore, share, revoke) against Decision 4; owner grants editor and viewer; nobody grants owner; editor cannot share; sharing with the owner → `InvalidShare`; re-share replaces the level; revoke removes access; revoking a non-collaborator → `CollaboratorNotFound` |
| `test_versions.py` | restore creates the next version with the old content and `restored_from`; earlier versions are untouched; undoing a restore by restoring the version before it; restore ignores the base version; restoring another document's version → `VersionNotFound`; viewer cannot restore |

### Other unit tests (changed)

| File | Change |
|---|---|
| `test_imports.py` | adds: every file in `collabdocs/domain/` imports only `dataclasses`, `enum`, `datetime`, `typing`, `__future__`, and `collabdocs.domain` modules |
| `test_memory_repositories.py` | rewritten for the new interface: list includes shared documents with `access`; `save_content` with a stale expected version writes nothing; versions listed newest first without content |
| `test_routes.py` | sharing flow; viewer `PUT` → 403; stranger → 404 on every new route; versions list and restore with a broadcast; `can_join` for a collaborator and a stranger. The Phase 3 test `test_can_join_only_own_documents` becomes "can join only readable documents" |

### Full-stack tests (`tests/test_sharing.py`, new)

1. Owner shares with B as editor → B lists, reads, and edits the document; owner sees the new content.
2. **Two different users edit the same document live:** A and B both join the room; B saves; A receives
   `document_updated` within 500 ms (same measurement as `test_realtime.py`).
3. Viewer reads but `PUT` → 403; non-collaborator → 404.
4. Version history: three saves → four versions listed; restore version 2 → version 5 with version 2's content
   and `restoredFrom: 2`; versions 1–4 are still there.
5. Owner revokes B → B gets 404 again.

### Measurements in `PROGRESS.md`

- Domain suite time, three runs (NFR3; expected well under one second).
- Load test thresholds unchanged and passing (`p95 < 200 ms`, no errors), now that every save also writes a version.

## 9. Out of scope

Do **not** add any of the following, even if it seems helpful:

- Use cases, DTOs, or input-validator classes; the email, password, and version-type checks stay in handlers. (Phase 5)
- Anything that consumes domain events: no broadcasts, notifications, or audit log driven by events. (Phase 5)
- CQRS, Event Sourcing, or other architectural patterns. (Phase 6)
- Transfer of ownership, an admin level, access expiry, comments, or a comment-only level (Decision 4).
- Deleting documents or versions, renaming documents.
- Automatic merging, locking, or any change to conflict handling (Decision 5).
- Permission checks inside repositories.
- Any change to nginx, Prometheus, Grafana, or the containers.

## Done when

| # | Criterion | How to verify |
|---|---|---|
| 1 | `collabdocs/domain/` exists and imports nothing from infrastructure or framework libraries | `test_imports.py` |
| 2 | Constructing an invalid `Document` raises a domain error | `test_document.py` |
| 3 | Permission checks go through `can_read` / `can_edit` / `can_restore` / `can_share`; no handler has its own rule | `test_permissions.py`; `routes.py` contains no comparison with `owner_id` |
| 4 | Two different users edit the same document live | `test_sharing.py` test 2, and by hand in two browsers |
| 5 | Versions can be listed and restored; restore creates a new version and keeps the rest | `test_versions.py`, `test_sharing.py` test 4 |
| 6 | Domain tests cover invariants, permissions, and versions with no infrastructure | `unit` service with `network_mode: none` |
| 7 | All Phase 1–3 tests pass; any changed test is listed in `PROGRESS.md` with the reason | `tests`, `recreate.sh`, `monitoring.sh`, `load`, `unit` |
| NFR3 | Domain suite runs in milliseconds | measurement in `PROGRESS.md` |
