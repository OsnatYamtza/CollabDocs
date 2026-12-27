# CollabDocs Phase 3 — Architecture Decisions

Phase 3 is a refactor: the external behavior stays the same, the internal structure improves.
It puts our own interfaces in front of the off-the-shelf libraries from Phases 1–2 and moves
cross-cutting concerns into one middleware pipeline.

## Requirements referenced

| ID | Requirement |
|---|---|
| FR1 | Route handlers do not import off-the-shelf libraries directly; all access goes through our abstractions |
| FR2 | Cross-cutting concerns (request correlation, structured logging, error mapping) are handled once in a middleware pipeline |
| FR3 | External API behavior is unchanged; all Phase 1 and Phase 2 tests still pass |
| NFR1 | Test isolation: unit tests run with no real infrastructure (no DB, no network, no real-time server) |
| NFR2 | Suite speed: the full test suite is faster than at the end of Phase 2 |
| NFR3 | One-file swap: switching the technology of any abstracted component touches only the file implementing that abstraction |

Quality-attribute ranking: Performance > Resilience > Scalability > Consistency > Maintainability.

### The three problems after Phase 2

1. **Direct technology coupling:** route handlers call the database driver, the real-time library,
   and the auth libraries directly. Swapping one, or mocking it in a test, means editing every handler.
2. **Tests need full infrastructure:** every test needs PostgreSQL, Redis, and running app instances.
3. **Duplicated cross-cutting code:** error responses are written by hand in about 15 places,
   and there is no request ID.

---

## 1. What to abstract

### Count (Phase 2 codebase)

All server code is in one file, `app.py` (400 lines). The count is per library: call sites,
and the route handlers they appear in.

| Library | Call sites | Where |
|---|---|---|
| Database (psycopg) | **14** | 10 queries, 1 connect, 3 exception references; spread over 9 handlers (register, login, me, list, create, get, update, healthz, join) |
| Real-time (Flask-SocketIO) | **7** | broadcast in the update handler; `SocketIO` setup; connect, disconnect, and join handlers; `join_room`; `ConnectionRefusedError` |
| Auth (PyJWT + bcrypt) | **5** | token encode, token decode, invalid-token exception; password hash in register, password check in login |
| Monitoring (prometheus-client) | **6** | metric definitions and updates in the request hook, the error handler, the `/prometheus` route, and the socket connect/disconnect handlers; **none inside a document or auth route handler** |

### Decision

**Abstract three targets: the database, real-time, and auth.**

- **Database** has the highest count and is spread over 9 handlers; a swap today means editing all of them (NFR3).
- **Real-time** is called from a route handler (the broadcast after a save) and needs a fake in tests (NFR1).
- **Auth** is called from route handlers (register, login) and from the token check (FR1).

**Not abstracted: monitoring.** It is already called only from cross-cutting code, not from route handlers,
so FR1 is already met for it. After Decision 3 it lives in the middleware, plus the connection gauge in the
real-time adapter. An interface would add files without lowering any count.

---

## 2. Shape of each abstraction

| Target | Shape | Implementations |
|---|---|---|
| Database | **Interface** — `DocumentRepository` and `UserRepository` | PostgreSQL (production), in-memory (tests) |
| Real-time | **Interface** — `RealtimeService` with one operation: broadcast a document update | Socket.IO (production), fake that records broadcasts (tests) |
| Auth | **Facade** — `AuthService` with `register`, `login`, `verify_token` | One implementation; uses `UserRepository`, bcrypt, and PyJWT |

### Justification

- **Database — interface:** the default shape. The in-memory implementation lets unit tests run without
  PostgreSQL (NFR1); only the PostgreSQL file contains SQL and imports psycopg (NFR3). The repositories are
  pure CRUD: ownership checks and validation stay in the route handlers.
- **Real-time — interface:** the route handler calls one operation and does not know about rooms or Redis (FR1).
  The fake records what was broadcast, so a test can check that a save triggered a broadcast without a
  real-time server (NFR1). The Socket.IO connect, disconnect, and join handlers live in the Socket.IO file.
- **Auth — facade:** register and login each combine three steps (hash or check the password, read or write
  the user, sign a token). The facade turns that into one call per route. It is the only file that imports
  bcrypt and PyJWT, so replacing either touches one file (NFR3). It depends on the `UserRepository` interface,
  so its tests run on the in-memory repository (NFR1).

### Alternatives rejected

| Option | Why not |
|---|---|
| Strategy | There is no runtime choice between implementations; production always uses one, tests always use the other |
| Direct usage | Breaks FR1 for these three targets; fits only monitoring (Decision 1) |

---

## 3. Cross-cutting concerns

### Concerns added

| Concern | What it does |
|---|---|
| Request correlation | A unique ID per request, returned in the `X-Request-ID` response header and included in the log line |
| Structured logging | One JSON line per request to stdout: request ID, user, method, path, status, duration |
| Centralized error handling | Handlers raise typed errors; one handler maps them to HTTP responses |
| Response timing | Request duration in the `X-Response-Time` response header and in the log line |

### Pipeline order

```
1. Request ID + start timer
2. Token check (protected paths only)
3. Route handler
4. Error mapping (typed error → status code + JSON body)
5. Response headers, metrics, log line
```

The log line is written last, so it records the final status even when the request failed.

### Custom error types

| Error | Status | Example |
|---|---|---|
| `ValidationError` | 400 | Empty title, missing content |
| `AuthenticationError` | 401 | Missing, malformed, or expired token; wrong password |
| `NotFoundError` | 404 | Unknown document, or a document owned by another user |
| `ConflictError` | 409 | Email already registered; stale version on save |
| `ServiceUnavailableError` | 503 | Database unreachable; the PostgreSQL adapter translates the driver's error, so psycopg is not imported anywhere else |

No `ForbiddenError`: another user's document returns 404 by design (Phase 2), and that stays (FR3).

### Deferred

| Middleware | Why not now |
|---|---|
| Rate limiting | Not required in this phase |
| CORS | The browser and the API share one origin behind nginx |

### Constraint from FR3

Response bodies stay exactly as in Phase 2 (for example `{"error": "authentication required"}`).
The new middleware only adds response headers, so the Phase 1 and Phase 2 tests pass unchanged.

---

## 4. Test fixture strategy

### Decision

**In-memory implementations are the default fixture.**

| Option | When to use |
|---|---|
| **In-memory implementations** | Default: same interface, data kept in a Python dict, reset for each test |
| Per-test mocks (`unittest.mock`) | Only to simulate a failure, for example the repository raising `ServiceUnavailableError` to check the 503 response |
| Containers in tests (testcontainers) | Not used: the PostgreSQL and Socket.IO adapters are already covered by the Phase 1 and Phase 2 tests, which run against the full Compose stack |

### Justification

- **NFR1:** in-memory implementations need no database, network, or real-time server.
- **NFR2:** a unit test takes milliseconds instead of a network round trip. They are written once and
  shared by all tests, unlike per-test mocks.
### NFR2: the existing suite runs in parallel

The Phase 1 and Phase 2 tests stay unchanged (FR3) and still need the full stack, and the new unit tests
are added on top, so the total time cannot drop from unit tests alone.

Baseline at the end of Phase 2 (3 runs): **13.1–13.6 s**. 10 s of that are two tests that check a refused
real-time connection: the Socket.IO test client always waits its full `wait_timeout` (5 s) even after the
server refuses, and the tests cannot be changed.

**Decision:** run the existing suite with pytest-xdist on 4 workers. Only the run command changes; no test
file changes. The tests are independent (each registers its own user), so they can run in parallel.

```
Sequential (end of Phase 2)   13.1–13.6 s
Parallel, 4 workers (trial)    6.2–6.4 s
Unit tests (new)               about 1 s, no infrastructure
```

---

## 5. Dependency injection

### Decision

**Explicit passing through a `create_app(deps)` factory.**

At startup, production builds the PostgreSQL repositories, the Socket.IO service, and the auth facade, and passes
them to `create_app`. Unit tests call `create_app` with the in-memory repositories and the fake real-time service.

### Justification

- **NFR1:** a test chooses its dependencies in one call, with no infrastructure.
- Three dependencies are simple to wire by hand; the wiring is visible in one place, and no library is added.

### Alternatives rejected

| Option | Why not |
|---|---|
| Custom DI container | Extra code to register and look up three objects |
| DI framework (e.g. dependency-injector) | A new library and its concepts, for three dependencies |

---

## Decisions Made

| # | Decision | Choice | Rationale | Trade-off | Revisit when |
|---|---|---|---|---|---|
| 1 | What to abstract | Database, real-time, auth; not monitoring | Highest call-site counts and used inside route handlers (DB 14, real-time 7, auth 5); monitoring is already outside route handlers (FR1, NFR3) | More files and one level of indirection | A library starts being called from route handlers, or monitoring needs to be swapped |
| 2 | Shape of each abstraction | Interfaces for DB and real-time (production + in-memory/fake); facade for auth | In-memory tests (NFR1); each library imported in one file (NFR3); one call per auth route (FR1) | Two implementations to keep in sync per interface | We need to choose an implementation at runtime (then Strategy) |
| 3 | Cross-cutting concerns | Request ID, JSON logging, typed errors mapped once, response timing; in that pipeline order | Written once, not in every handler (FR2); response bodies unchanged (FR3) | Errors flow through exceptions, which is less explicit than returning a response | We need rate limiting or cross-origin access |
| 4 | Test fixtures | In-memory implementations by default; mocks only for failures; no testcontainers; existing suite run in parallel (4 workers) | No infrastructure (NFR1); milliseconds per test; existing suite 13.1–13.6 s → ~6.3 s without changing a test (NFR2) | In-memory behavior can drift from PostgreSQL; covered by the existing full-stack tests | In-memory and PostgreSQL behavior diverge in a way the full-stack tests miss |
| 5 | Dependency injection | Explicit `create_app(deps)` factory, no framework | Tests swap dependencies in one call (NFR1); no new library | Wiring is written by hand | The number of dependencies grows enough that manual wiring becomes error-prone |
