# CollabDocs Phase 5 — Spec

Phase 5 adds an application layer: use cases that take over the orchestration still living in the
route handlers, DTOs that define what crosses the API, one error envelope, and an event dispatcher
that finally consumes the Phase 4 domain events. The reasons behind every choice are in `phase5-decisions.md`.
Build exactly what this spec describes; do not add anything from the Out of scope list.
Everything in `phase1-spec.md` through `phase4-spec.md` still applies unless this spec changes it.

## 0. Ground rules

1. **Behavior stays** except where this spec changes it on purpose: every status code, success body,
   header, and Socket.IO event stays the same. The only observable changes are the error envelope (section 5).
2. **Prior tests:** update a Phase 1–4 test only where the error envelope legitimately changes what it checks
   (whole-body comparisons, the conflict `current` field). Record every changed test in `PROGRESS.md`
   (file, test, why). Never skip or delete a test.
3. **Same infrastructure:** no new container, no new library, same pinned versions.
4. **Thin handlers:** every route handler is parse → call one use case or service → return. If a handler
   needs more, stop and report it; do not add logic to the handler.

## 1. Technology stack

| Component | Choice | Change from Phase 4 |
|---|---|---|
| Application layer | Plain Python in `collabdocs/application/`; standard library, `collabdocs.domain`, and `collabdocs.errors` only | new |
| Event dispatcher | In-process, synchronous, own code (no library) | new |
| Everything else | as in Phase 4 | — |

## 2. File layout

```
architecture_project/
├── phase5-decisions.md                 # existing
├── phase5-spec.md                      # this file
├── README.md                           # changed — application layer, use case test command
├── collabdocs/
│   ├── application/                    # new — imports no Flask, Socket.IO, psycopg, bcrypt, jwt, prometheus
│   │   ├── __init__.py
│   │   ├── dtos.py                     # request and response DTOs (section 3)
│   │   ├── mappers.py                  # domain object → response DTO
│   │   ├── dispatcher.py               # EventDispatcher, RecordingDispatcher (section 6)
│   │   ├── event_handlers.py           # broadcast and audit log handlers
│   │   ├── documents.py                # ListDocuments, CreateDocument, GetDocument, EditDocument, JoinDocument
│   │   ├── sharing.py                  # ListCollaborators, ShareDocument, RevokeAccess
│   │   └── versions.py                 # ListVersions, GetVersion, RestoreVersion
│   ├── presenters.py                   # new — response DTO → JSON dict (camelCase); no Flask
│   ├── health_service.py               # new — HealthService (wraps documents.ping)
│   ├── auth_service.py                 # changed — adds current_user
│   ├── errors.py                       # changed — no HTTP status; ValidationError gains fields
│   ├── middleware.py                   # changed — one error table, uniform envelope (section 5)
│   ├── realtime.py                     # changed — broadcast_document takes DocumentDetails
│   ├── socketio_realtime.py            # changed — converts the DTO with presenters
│   ├── fake_realtime.py                # changed — converts the DTO with presenters
│   ├── routes.py                       # changed — thin handlers only
│   ├── app_factory.py                  # changed — composition root: builds use cases, dispatcher, handlers
│   └── (domain/, repositories, metrics unchanged)
├── public/
│   └── editor.html                     # changed — reads the conflict document from details.current
└── tests/
    ├── test_api.py                     # changed — error envelope assertions only
    └── unit/
        ├── application/                # new
        │   ├── test_documents.py
        │   ├── test_sharing.py
        │   ├── test_versions.py
        │   ├── test_dispatcher.py
        │   └── test_mappers.py
        ├── test_imports.py             # changed — application and routes checks
        ├── test_middleware.py          # changed — envelope
        └── test_routes.py              # changed — envelope assertions only
```

`app.py`, `tests/unit/conftest.py`, and the `create_app(documents, users, realtime, auth, ...)` signature stay as they are.

## 3. DTOs (`application/dtos.py`)

All DTOs are `@dataclass(frozen=True)`. They hold plain values only: `str`, `int`, `bool`, `datetime`, `None`,
tuples of DTOs. No domain object, no Flask object.

### Request DTOs

Each has a `parse` classmethod that turns raw request values into the DTO. `parse` is the only place that
raises `ValidationError` (`invalid_input`). It keeps exactly today's checks and messages; it adds no new rule.

| DTO | Fields | `parse(...)` arguments and checks |
|---|---|---|
| `RegisterRequest` | `email`, `password` | `(body)`; email trimmed and lowercased; `"@"` missing → `a valid email is required`; password shorter than 8 → `password must be at least 8 characters` |
| `LoginRequest` | `email`, `password` | `(body)`; same normalization, no checks |
| `ListDocumentsRequest` | `user_id` | — |
| `CreateDocumentRequest` | `user_id`, `title` | `(user_id, body)`; `title = str(body.get("title", ""))`; the title rules stay in `Document` |
| `GetDocumentRequest` | `user_id`, `document_id` | — |
| `EditDocumentRequest` | `user_id`, `document_id`, `content`, `base_version` | `(user_id, document_id, body)`; no `content` → `content is required`; `version` not an int (bool rejected) → `version must be an integer` |
| `JoinDocumentRequest` | `user_id`, `document_id` | — |
| `ListCollaboratorsRequest` | `user_id`, `document_id` | — |
| `ShareDocumentRequest` | `user_id`, `document_id`, `email`, `access` | `(user_id, document_id, body)`; email trimmed and lowercased; `access = str(body.get("access", ""))` (the domain rejects bad values, as today) |
| `RevokeAccessRequest` | `user_id`, `document_id`, `target_user_id` | — |
| `ListVersionsRequest` | `user_id`, `document_id` | — |
| `GetVersionRequest` | `user_id`, `document_id`, `number` | `number` stays the raw URL text; a non-number is `version not found`, as today |
| `RestoreVersionRequest` | `user_id`, `document_id`, `number` | same as `GetVersionRequest` |

`body` may be `None` (no JSON); `parse` treats it as `{}`. Each `ValidationError` carries
`fields={"<field>": "<message>"}`.

### Response DTOs

| DTO | Fields |
|---|---|
| `DocumentSummary` | `id`, `title`, `updated_at`, `access` |
| `DocumentDetails` | `id`, `title`, `content`, `version`, `created_at`, `updated_at`, `access` (`None` when not for one user: broadcasts and conflicts) |
| `Person` | `user_id`, `email` (`None` if unknown) |
| `CollaboratorEntry` | `user_id`, `email`, `access` |
| `CollaboratorList` | `owner: Person`, `collaborators: tuple[CollaboratorEntry, ...]` sorted by email |
| `VersionSummary` | `number`, `saved_by: Person`, `saved_at`, `restored_from` |
| `VersionDetails` | `number`, `title`, `content`, `saved_by: Person`, `saved_at`, `restored_from` |

## 4. Mappers, presenters, use cases

### `application/mappers.py` — free functions, the only code that knows domain and DTO fields

```python
def document_details(doc: Document, user_id: str | None = None) -> DocumentDetails
def document_summary(row: dict) -> DocumentSummary                 # row from list_for_user
def collaborator_list(doc: Document, users: UserRepository) -> CollaboratorList
def version_summary(v: Version, emails: dict) -> VersionSummary
def version_details(v: Version, emails: dict) -> VersionDetails
```

### `presenters.py` — response DTO → JSON dict

One function per DTO, producing exactly today's JSON (camelCase, `utc()` time format). `document_json`
omits `access` when it is `None`. Also `auth_json(user, token)` and `user_json(user)` for auth responses.
Pure functions, no Flask import. Used by route handlers, the error middleware (conflict details),
and the real-time adapters.

### Use cases

Each use case is a class with its dependencies in `__init__` and one method `execute(request) -> response`.
Dependencies are only: `documents: DocumentRepository`, `users: UserRepository`,
`dispatcher: EventDispatcher`, `clock` (a function returning the current UTC time), `new_id` (a function returning a new id string).

Shared private helper in `documents.py`:

```python
def load_readable(documents, document_id, user_id) -> Document
    # not a UUID, missing, or not can_read → NotFoundError("document not found")
```

| Use case | Steps | Returns |
|---|---|---|
| `ListDocuments` | `list_for_user` → map | `list[DocumentSummary]` |
| `CreateDocument` | `Document.create(new_id(), user_id, title, clock())` → `add` → publish events | `DocumentDetails` (with access) |
| `GetDocument` | `load_readable` | `DocumentDetails` (with access) |
| `EditDocument` | `load_readable` → `edit` → `save_content`; on `VersionConflict` or `False`: reload, raise `ConflictError("document was changed by someone else", current=document_details(current))` → publish events | `DocumentDetails` (with access) |
| `JoinDocument` | not a UUID or missing → `False`; else `can_read` | `bool` |
| `ListCollaborators` | `load_readable` → map | `CollaboratorList` |
| `ShareDocument` | `load_readable` → `can_share` else `PermissionDenied` (before the email lookup, as today) → `get_by_email`, none → `NotFoundError("user not found")` → `share` → `save_collaborators` → publish events | `CollaboratorList` |
| `RevokeAccess` | `load_readable` → `revoke` → `save_collaborators` → publish events | `None` |
| `ListVersions` | `load_readable` → `list_versions` → look up emails → map | `list[VersionSummary]` |
| `GetVersion` | `load_readable` → `get_version`, none or non-number → `NotFoundError("version not found")` → map | `VersionDetails` |
| `RestoreVersion` | `load_readable` → load version as above → `restore` → `save_content(expected = version before restore)`; `False` → reload, `ConflictError` as in `EditDocument` → publish events | `DocumentDetails` (with access) |

"Publish events" always means: after the save succeeded, `dispatcher.publish(doc.pull_events(), doc)`.
No use case calls the real-time service.

## 5. Errors and middleware

### `errors.py`

Error classes keep their names and messages but lose `status` and `body()`: HTTP lives only in the middleware.

| Class | Extra |
|---|---|
| `AppError(message)` | base |
| `ValidationError(message, fields=None)` | `fields`: dict field → message |
| `AuthenticationError(message)` | — |
| `NotFoundError(message)` | — |
| `ConflictError(message, current=None)` | `current`: `DocumentDetails` or `None` |
| `ServiceUnavailableError()` | message `database unavailable` |

### One table in `middleware.py`

| Error type | Status | `code` |
|---|---|---|
| `ValidationError` | 400 | `invalid_input` |
| `InvalidTitle`, `InvalidContent`, `InvalidShare` | 400 | `rule_violation` |
| `AuthenticationError` | 401 | `unauthenticated` |
| `PermissionDenied` | 403 | `permission_denied` |
| `NotFoundError`, `CollaboratorNotFound`, `VersionNotFound` | 404 | `not_found` |
| `ConflictError`, `VersionConflict` | 409 | `conflict` |
| `ServiceUnavailableError` | 503 | `unavailable` |
| anything else | 500 | `internal` (message `internal error`) |

Flask's own `HTTPException` (unknown URL, wrong method) keeps Flask's normal response, as today.

### Envelope

```json
{"error": "version must be an integer", "code": "invalid_input", "requestId": "…", "details": {"fields": {"version": "version must be an integer"}}}
```

- `error`: the message, unchanged from Phase 4.
- `code`: from the table.
- `requestId`: `g.request_id` (same value as the `X-Request-ID` header).
- `details`: present only when non-empty: `{"fields": ...}` for `ValidationError` with fields;
  `{"current": document_json(current)}` for `ConflictError` with a current document.

The existing logging (`g.error` for 500 and 503) stays.

## 6. Events and side effects

### `application/dispatcher.py`

```python
class EventDispatcher:
    def subscribe(self, event_type: type, handler) -> None: ...
    def publish(self, events: list, document) -> None: ...
        # for each event, in order, call every handler subscribed to its type: handler(event, document)
        # a handler that raises is logged (one JSON error line to stdout: event type, handler, error)
        # and the remaining handlers still run; publish never raises

class RecordingDispatcher:
    """For use case tests: keeps (event, document) pairs in .published, calls nothing."""
```

### `application/event_handlers.py`

| Handler | Subscribed to | Does |
|---|---|---|
| `broadcast_handler(realtime)` → handler | `DocumentEdited`, `VersionRestored` | `realtime.broadcast_document(document_details(document))` (no access) |
| `audit_handler` | all five events | one JSON line to stdout: `{"time", "level": "info", "type": "audit", "event": <class name>, "document_id", "user_id"}` plus the event's extra fields as plain values |

### Wiring (`app_factory.py`)

`create_app` builds one `EventDispatcher`, subscribes the handlers above, builds every use case with the
repositories, the dispatcher, `clock` and `new_id`, builds `HealthService(documents)`, and passes the use
cases, `auth`, and the health service to `register_routes`. `realtime.attach(app, auth.verify_token, can_join)`
gets `can_join = lambda user_id, doc_id: join_document.execute(JoinDocumentRequest(user_id, doc_id))`.

### Real-time interface

`RealtimeService.broadcast_document(document: DocumentDetails)`. `SocketIORealtime` and `FakeRealtime` convert
it with `presenters.document_json` before sending or recording, so the Socket.IO payload and
`FakeRealtime.broadcasts` keep the Phase 4 shape.

## 7. Route handlers (`routes.py`)

`register_routes(app, use_cases, auth, health, instance_name, public_dir)`. `routes.py` imports nothing
from `collabdocs.domain`, the repositories, or the real-time modules. Every handler has this shape:

```python
@app.put("/api/documents/<doc_id>")
def update_document(doc_id):
    req = EditDocumentRequest.parse(g.user_id, doc_id, request.get_json(silent=True))
    return jsonify(document_json(use_cases.edit_document.execute(req)))
```

| Handler | Calls |
|---|---|
| `index` | static file (unchanged) |
| `register`, `login` | `auth.register(req.email, req.password)` / `auth.login(...)` after `RegisterRequest.parse` / `LoginRequest.parse` |
| `logout` | nothing (204, unchanged) |
| `me` | `auth.current_user(g.user_id)` — returns the user or raises `AuthenticationError("authentication required")` |
| the eleven document routes | one use case each (section 4) |
| `healthz` | `health.check()` → `True`/`False`; same bodies and status as today |
| `json_metrics`, `prometheus` | `metrics` module (unchanged) |

## 8. Frontend

`editor.html`: the two places that read `(await res.json()).current` read `.details.current`. Nothing else changes.

## 9. Tests

| Tests | Command | Needs |
|---|---|---|
| Unit, including domain and application | `docker compose --profile test run --rm unit` | nothing |
| Use cases only (NFR3) | `docker compose --profile test run --rm unit pytest -q tests/unit/application` | nothing |
| API, real-time, sharing | `docker compose --profile test run --rm tests` | running stack |
| Recreate, monitoring, load | as in Phase 4 | running stack |

### Use case tests (`tests/unit/application/`) — in-memory repositories, `RecordingDispatcher` or `EventDispatcher` with `FakeRealtime`, fixed `clock`; no Flask

| File | Covers |
|---|---|
| `test_documents.py` | create returns `DocumentDetails` with `access="owner"` and publishes `DocumentCreated`; get by a stranger → `NotFoundError`; edit publishes `DocumentEdited` with the saved document; stale version → `ConflictError` with `current` and nothing published; failed save (repository `fail`) publishes nothing; `parse` errors with `fields`; `JoinDocument` for owner, collaborator, stranger, bad id |
| `test_sharing.py` | share returns `CollaboratorList` sorted by email and publishes `DocumentShared`; viewer sharing → `PermissionDenied` before the email lookup; unknown email → `NotFoundError`; revoke publishes `AccessRevoked` |
| `test_versions.py` | list without content; get with content; bad number → `NotFoundError`; restore publishes `VersionRestored`; viewer restore → `PermissionDenied` |
| `test_dispatcher.py` | handlers run in subscription order for their type only; a raising handler is logged and the next one still runs; edit and restore through `EventDispatcher` + `FakeRealtime` broadcast exactly once; share, revoke, create broadcast nothing; every event writes one audit line |
| `test_mappers.py` | NFR2: adding an attribute to a `Document` instance does not change `document_details` or `document_json`; each presenter's keys equal today's JSON keys |

### Other unit tests

| File | Change |
|---|---|
| `test_imports.py` | adds: files in `collabdocs/application/` import no third-party library and nothing from `collabdocs` except `domain`, `errors`, `repositories`, and `application`; `routes.py` imports nothing from `collabdocs.domain`, the repositories, or the real-time modules |
| `test_middleware.py` | envelope: `error`, `code`, `requestId` for every row of the table; `details.fields` for validation; `details.current` for a conflict; 500 has `code: internal` |
| `test_routes.py` | whole-body error comparisons become `error` + `code` checks; `["current"]` becomes `["details"]["current"]`. No other change |

### Full-stack tests

`test_api.py`: the two whole-body error comparisons (invalid login, missing token) become `error` + `code`
checks; the conflict test reads `details.current`. `test_realtime.py` and `test_sharing.py` are unchanged.

### Measurements in `PROGRESS.md`

- Unit suite time, and use case suite time (three runs each).
- Load test thresholds unchanged and passing (`p95 < 200 ms`, no errors).

## 10. Out of scope

Do **not** add any of the following, even if it seems helpful:

- CQRS, Event Sourcing, or microservice extraction. (Phase 6 — analysis only.)
- An external message queue, outbox table, or asynchronous handlers (Decision 4 switch condition not met).
- New side effects beyond broadcast and the audit log line (no emails, no notifications).
- New validation rules: `parse` keeps exactly today's checks.
- Rate limiting or CORS middleware (still deferred).
- URL versioning or any change to success responses.
- A DI framework or container: wiring stays explicit in `create_app`.
- Any change to the domain, the repositories, the database schema, nginx, Prometheus, Grafana, or the containers.

## Done when

| # | Criterion | How to verify |
|---|---|---|
| 1 | Every route handler is parse → one use case or service → return; no domain calls, repository access, or side effects | `routes.py` by inspection; `test_imports.py` routes check |
| 2 | No domain object is returned from any endpoint; response DTOs at every boundary | presenters take only DTOs; `test_mappers.py` |
| 3 | Use case files import nothing from the web framework | `test_imports.py` application check |
| 4 | Every error type maps to one status and the envelope is uniform | `test_middleware.py`; one table in `middleware.py` |
| 5 | Domain events are consumed; broadcasts happen because of `DocumentEdited` / `VersionRestored` | `test_dispatcher.py`; no `broadcast_document` call outside `event_handlers.py` and the real-time adapters |
| 6 | All Phase 1–4 tests pass; every changed test is listed in `PROGRESS.md` with the reason | `unit`, `tests`, `recreate.sh`, `monitoring.sh`, `load` |
| NFR3 | Use case tests run with in-memory dependencies only | `unit` service with `network_mode: none` |
