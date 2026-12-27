# CollabDocs Phase 3 — Spec

Phase 3 is a refactor: **the external behavior stays exactly the same.** It moves the off-the-shelf libraries
behind our own abstractions and moves cross-cutting concerns into one middleware pipeline.
The reasons behind every choice below are in `phase3-decisions.md`.
Build exactly what this spec describes; do not add anything from the Out of scope list.
Everything in `phase1-spec.md` and `phase2-spec.md` still applies unless this spec changes it.

## 0. Ground rules

1. **No Phase 1 or Phase 2 test file changes.** `tests/test_api.py`, `tests/test_realtime.py`, `tests/recreate.sh`,
   `tests/monitoring.sh`, and `tests/load.js` stay byte-for-byte the same. If one fails, the refactor changed
   behavior: fix the code, never the test.
2. **Same responses.** Every status code, JSON body, and Socket.IO event stays as in Phase 2.
   The only additions are two response headers (section 5).
3. **Same infrastructure.** No new container in the running stack; same nginx, Redis, PostgreSQL, Prometheus, Grafana.
4. **Same pinned versions** as Phase 2. New test-only packages are listed in section 1.

## 1. Technology stack

| Component | Choice | Change from Phase 2 |
|---|---|---|
| Server code | Python 3.12, Flask, one package `collabdocs/` | changed — split out of the single `app.py` |
| Interfaces | `typing.Protocol` | new |
| Unit tests | pytest, no infrastructure | new |
| Parallel test runner | pytest-xdist, 4 workers | new — for the existing suite (NFR2) |

Pinned versions (new only):

| Item | Version |
|---|---|
| `tests/requirements.txt` | adds `pytest-xdist==3.6.1` |
| `tests/unit/requirements.txt` | `pytest==8.3.3` (plus the app's `requirements.txt`) |

## 2. File layout

```
architecture_project/
├── phase3-decisions.md                 # existing
├── phase3-spec.md                      # this file
├── app.py                              # changed — only builds production dependencies and calls create_app
├── Dockerfile                          # changed — also copies collabdocs/
├── docker-compose.yml                  # changed — adds the "unit" test service
├── README.md                           # changed — unit test command
├── collabdocs/
│   ├── __init__.py
│   ├── app_factory.py                  # create_app(deps): the Flask app, middleware, routes
│   ├── errors.py                       # custom error types
│   ├── middleware.py                   # cross-cutting pipeline (section 5)
│   ├── metrics.py                      # all metrics; the only file importing prometheus_client
│   ├── routes.py                       # route handlers; imports no off-the-shelf library except Flask
│   ├── repositories.py                 # interfaces: DocumentRepository, UserRepository
│   ├── postgres_repositories.py        # the only file importing psycopg
│   ├── memory_repositories.py          # in-memory implementations
│   ├── realtime.py                     # interface: RealtimeService
│   ├── socketio_realtime.py            # the only file importing flask_socketio
│   ├── fake_realtime.py                # fake that records broadcasts
│   └── auth_service.py                 # AuthService facade; the only file importing bcrypt and jwt
└── tests/
    ├── Dockerfile                      # changed — run command only: pytest -n 4
    ├── requirements.txt                # changed — adds pytest-xdist
    ├── test_api.py, test_realtime.py, recreate.sh, monitoring.sh, load.js   # unchanged
    └── unit/
        ├── Dockerfile                  # new
        ├── requirements.txt            # new
        ├── conftest.py                 # fixtures: app built with in-memory dependencies
        ├── test_memory_repositories.py
        ├── test_fake_realtime.py
        ├── test_auth_service.py
        ├── test_middleware.py
        ├── test_routes.py
        └── test_imports.py             # each library is imported in exactly one file
```

## 3. Abstractions

### `repositories.py` — interfaces (pure CRUD, no permission checks, no validation)

```python
class DocumentRepository(Protocol):
    def list_by_owner(self, owner_id: str) -> list[dict]: ...          # newest updated first
    def create(self, owner_id: str, title: str) -> dict: ...
    def get(self, doc_id: str, owner_id: str) -> dict | None: ...
    def update_content(self, doc_id: str, owner_id: str, content: str, version: int) -> dict | None: ...
        # updates only if the stored version equals `version`; returns the new row or None
    def ping(self) -> None: ...                                          # raises ServiceUnavailableError if unreachable

class UserRepository(Protocol):
    def create(self, email: str, password_hash: str) -> dict | None: ...  # None if the email exists
    def get_by_email(self, email: str) -> dict | None: ...
    def get_by_id(self, user_id: str) -> dict | None: ...
```

- Rows are plain dicts with the Phase 2 column names (`id`, `owner_id`, `title`, `content`, `version`,
  `created_at`, `updated_at`; users: `id`, `email`, `password_hash`).
- The owner filter in `get` and `update_content` is part of the query, exactly as in Phase 2 (`AND owner_id = %s`).

### `postgres_repositories.py`

- Moves the Phase 2 SQL here unchanged. One connection per call (`connect_timeout=1`), as in Phase 2.
- Translates `psycopg.OperationalError` into `ServiceUnavailableError`; `ping` translates any `psycopg.Error`.
- `UserRepository.create` returns `None` on `psycopg.errors.UniqueViolation`.

### `memory_repositories.py`

- Same interfaces, data in dicts, with the same ordering and version rules. Each instance starts empty.
- Constructor flag `fail=False`; when `True`, every method raises `ServiceUnavailableError` (for 503 tests).

### `realtime.py` — interface

```python
class RealtimeService(Protocol):
    def attach(self, app, verify_token, can_join) -> None: ...
        # verify_token(token) -> user_id | None ; can_join(user_id, doc_id) -> bool
    def broadcast_document(self, doc: dict) -> None: ...                 # event "document_updated" to room doc:<id>
```

### `socketio_realtime.py`

- Creates `SocketIO(async_mode="threading", message_queue=REDIS_URL)` and calls `init_app(app)` in `attach`.
- Holds the Phase 2 `connect`, `disconnect`, and `join` handlers, using the two callbacks for the token and
  ownership checks. Same refusal (`ConnectionRefusedError("unauthorized")`), same `join` acks, same room names.
- Updates the `realtime_connections` gauge through `metrics.py`.

### `fake_realtime.py`

- `attach` does nothing; `broadcast_document` appends the document to a `broadcasts` list.

### `auth_service.py` — facade

```python
class AuthService:
    def __init__(self, users: UserRepository, secret: str, bcrypt_rounds: int = 9): ...
    def register(self, email: str, password: str) -> tuple[dict, str]: ...  # (user, token); ConflictError if taken
    def login(self, email: str, password: str) -> tuple[dict, str]: ...     # AuthenticationError("invalid email or password")
    def verify_token(self, token: str) -> str | None: ...                    # user id, or None
```

- Same token rules as Phase 2 (HS256, `sub`, `email`, `exp` = 24 hours). Production uses cost 9.
- Unit tests pass `bcrypt_rounds=4` for speed.
- Email and password validation (`400`) stays in the route handler (Phase 5 moves it).

### `app_factory.py` and `app.py`

```python
def create_app(documents, users, realtime, auth) -> Flask
```

- `app.py` builds `PostgresDocumentRepository`, `PostgresUserRepository`, `SocketIORealtime`, and `AuthService`
  from the same environment variables as Phase 2, and calls `create_app`. gunicorn still runs `app:app`.
- `can_join(user_id, doc_id)` is defined in `routes.py` (it checks ownership with the repository) and passed to `attach`.

### `routes.py`

- The same routes, with the same validation and messages as Phase 2.
- Handlers call only the abstractions and raise the error types from section 4. They do not build error responses.
- The ownership rule stays in the handlers (passing `g.user_id` as `owner_id`); not found or not owned → `NotFoundError`.
- After a successful `PUT`: `realtime.broadcast_document(doc)`.
- `/healthz` calls `documents.ping()` and returns the Phase 2 bodies (`200` healthy / `503` unhealthy).
- The JSON `/metrics` and `/prometheus` routes return what `metrics.py` produces, unchanged.

## 4. Error types (`errors.py`)

| Error | Status | Body |
|---|---|---|
| `ValidationError(message)` | 400 | `{"error": message}` |
| `AuthenticationError(message)` | 401 | `{"error": message}` |
| `NotFoundError(message)` | 404 | `{"error": message}` |
| `ConflictError(message, current=None)` | 409 | `{"error": message}`, plus `"current": ...` when given |
| `ServiceUnavailableError` | 503 | `{"error": "database unavailable"}` |

All five inherit from `AppError(status, message)`. Messages are exactly the Phase 2 strings.

## 5. Middleware pipeline (`middleware.py`)

Registered once by `create_app`, in this order:

| Step | Hook | What it does |
|---|---|---|
| 1 | `before_request` | `g.request_id = uuid4()` and start the timer |
| 2 | `before_request` | Token check on the Phase 2 protected paths (`/api/documents`, `/api/auth/logout`, `/api/auth/me`); sets `g.user_id` or raises `AuthenticationError("authentication required")` |
| 3 | — | Route handler |
| 4 | `errorhandler` | `AppError` → its status and body. `HTTPException` (404, 405) passes through unchanged. Any other exception → `500 {"error": "internal error"}` and counts `app_exceptions_total` |
| 5 | `after_request` | Adds `X-Request-ID` and `X-Response-Time` (milliseconds, e.g. `12ms`); updates the Phase 1 counters and the Prometheus metrics; writes the log line |

### Log line

One JSON line per request to stdout, the Phase 2 fields plus `request_id` and `user_id`:

```json
{"time": "...", "level": "info", "instance": "app1", "request_id": "...", "user_id": "...",
 "method": "PUT", "path": "/api/documents/...", "status": 200, "duration_ms": 12}
```

- `user_id` is `null` when there is none. `level` is `error` and `error` is set for 5xx, as in Phase 2.
- Unchanged from Phase 2: `/prometheus` is neither counted nor logged; `/healthz` with 200 is counted but not logged.

## 6. Infrastructure changes

- `Dockerfile`: add `COPY collabdocs/ collabdocs/`. Command unchanged.
- `tests/Dockerfile`: the command becomes `pytest -v -n 4 test_api.py test_realtime.py`.
- `docker-compose.yml`: new service `unit` (profile `test`), built from `tests/unit/Dockerfile` with context `.`,
  `network_mode: none` (proves there is no network), no `depends_on`.
- `tests/unit/Dockerfile`: `python:3.12-slim`, installs the app's `requirements.txt` and `tests/unit/requirements.txt`,
  copies `collabdocs/` and `tests/unit/`, runs `pytest -v tests/unit`.

## 7. Tests

| Tests | Command | Needs |
|---|---|---|
| Unit (new) | `docker compose --profile test run --rm unit` | nothing — no stack, no network |
| API + real-time (Phase 1–2, unchanged) | `docker compose --profile test run --rm tests` | running stack |
| Recreate, monitoring, load (unchanged) | as in Phase 2 | running stack |

### Unit tests (all with in-memory dependencies, through `create_app` where HTTP is involved)

| File | Covers |
|---|---|
| `test_memory_repositories.py` | create, get, list order, owner filter, version update and stale version, duplicate email → `None`, `fail=True` |
| `test_fake_realtime.py` | broadcasts are recorded in order |
| `test_auth_service.py` | register → token valid; login ok; wrong password and unknown email → same error; duplicate → `ConflictError`; expired and tampered token → `None` |
| `test_middleware.py` | `X-Request-ID` present and unique per request; `X-Response-Time` present; each `AppError` → its status and body; unexpected exception → 500 body; no token → 401; one log line with `request_id`, `user_id`, `status`; the 404/405 pass-through |
| `test_routes.py` | create → get → put → broadcast recorded; stale version → 409 with `current`; another user's document → 404 and no broadcast; repository `fail=True` → 503; `/healthz` 503 body |
| `test_imports.py` | Reads every file in `collabdocs/`: `psycopg` only in `postgres_repositories.py`, `flask_socketio` only in `socketio_realtime.py`, `bcrypt` and `jwt` only in `auth_service.py`, `prometheus_client` only in `metrics.py`; `routes.py` imports none of them |

### NFR2 measurement

Run the unit suite and the existing suite three times each and record `pytest`'s reported time in `PROGRESS.md`.
Baseline (end of Phase 2): 13.1–13.6 s. Expected: existing suite ~6–7 s, unit suite about 1 s.

## 8. Out of scope

Do **not** add any of the following, even if it seems helpful:

- Business rules moved out of route handlers into a domain layer; ownership checks stay in handlers. (Phase 4)
- Use cases, DTOs, or input-validator classes. (Phase 5)
- Permission checks or validation inside repositories. (Phases 4 and 5)
- CQRS, Event Sourcing, or other architectural patterns. (Phase 6)
- An interface around monitoring (Decision 1), a DI container or framework (Decision 5).
- Rate limiting, CORS.
- A connection pool or any performance change.
- Any change to the frontend, nginx, the database schema, Prometheus, or Grafana.

## Done when

| # | Criterion | How to verify |
|---|---|---|
| 1 | No route handler imports an off-the-shelf library; all access goes through the abstractions | `test_imports.py` |
| 2 | Request ID, structured logging, and error mapping are handled once in the middleware, not in handlers | `test_middleware.py`; `routes.py` contains no `jsonify({"error"` |
| 3 | New unit tests run without infrastructure: in-memory implementations and middleware | `unit` service with `network_mode: none` |
| 4 | All Phase 1 and Phase 2 tests pass without changes | `tests`, `recreate.sh`, `monitoring.sh`, `load`; checksums of those five files taken before the build match after it |
| 5 | Swapping one technology touches one file | `test_imports.py` |
| NFR2 | The full suite is faster than at the end of Phase 2 | Measurement in `PROGRESS.md` |
