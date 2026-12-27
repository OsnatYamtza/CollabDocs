# CollabDocs Phase 6 — Architecture Analysis

Five analyses of the Phase 5 codebase. Every answer points to files, classes and decisions that exist
in `collabdocs/`. Decisions are cited as ADRs (`adrs/`); scale stages are from `scaling-roadmap.md`.

No feature code was written in Phase 6.

---

## 1. Pattern recognition

### Patterns in the codebase

"Explicit" means we chose the pattern by name at the time. "Recognized" means we built it for another
reason and are naming it now.

| # | Pattern | Where in code | Phase | Problem it solves | Explicit or recognized |
|---|---|---|---|---|---|
| 1 | **Load balancer + stateless instances** (shared-nothing) | `nginx.conf` (`upstream app`), `docker-compose.yml` (`app1`, `app2`) | 1 | One instance is a single point of failure; scale by adding instances | Explicit ([ADR 0001](adrs/0001-stateless-instances-behind-nginx.md)) |
| 2 | **Optimistic concurrency control** | `Document.edit` (`domain/document.py`); `UPDATE ... WHERE version = %s` in `PostgresDocumentRepository.save_content` | 1, moved into the domain in 4 | Two instances saving the same document must not silently overwrite each other | Explicit ([ADR 0002](adrs/0002-postgresql-optimistic-locking.md)) |
| 3 | **Health check endpoint** | `/healthz` in `routes.py`, `HealthService` (`health_service.py`) | 1 | Know an instance is alive without reading logs | Explicit |
| 4 | **Structured logging + correlation ID** | `middleware.py` (`X-Request-ID`, one JSON line per request) | 1 (logs), 3 (request ID) | Follow one request across log lines; machine-searchable logs | Explicit |
| 5 | **Publish–subscribe (between processes)** | Redis pub/sub under `SocketIORealtime` (`socketio_realtime.py`) | 2 | A save on `app1` must reach viewers connected to `app2` | Explicit ([ADR 0006](adrs/0006-realtime-socketio-redis.md)) |
| 6 | **Sticky sessions** | `ip_hash` in `upstream app_realtime` (`nginx.conf`) | 2 | Socket.IO needs a client to stay on one instance | Explicit |
| 7 | **Debounce** | Autosave timer in `public/editor.html` (2 s after the last keystroke) | 2 | Ten times fewer writes than saving every keystroke | Explicit |
| 8 | **Object pool** | `psycopg_pool.ConnectionPool`, one per database URL (`postgres_repositories.py`) | 2 | Opening a connection per request is slow | Recognized: added for latency, not by pattern name |
| 9 | **Repository** | `DocumentRepository`, `UserRepository` (`repositories.py`) | 3 | Business code should not contain SQL | Explicit ([ADR 0007](adrs/0007-ports-and-in-memory-adapters.md)) |
| 10 | **Ports and Adapters (Hexagonal)** | Ports: `repositories.py`, `realtime.py` (`typing.Protocol`). Adapters: `postgres_repositories.py`, `memory_repositories.py`, `socketio_realtime.py`, `fake_realtime.py` | 3 | Swap infrastructure and test without it | Recognized: we said "interfaces"; the shape is Hexagonal |
| 11 | **Facade** | `AuthService` (`auth_service.py`) over bcrypt, PyJWT and `UserRepository` | 3 | One call per auth operation instead of three steps | Explicit |
| 12 | **Test double (Fake)** | `MemoryDocumentRepository`, `MemoryUserRepository`, `FakeRealtime`, `RecordingDispatcher` | 3, 5 | Unit tests without PostgreSQL or Socket.IO; 131 tests in about 1 s | Explicit |
| 13 | **Middleware pipeline** (Chain of Responsibility) | `middleware.py`: request ID → token check → handler → error mapping → headers, metrics, log | 3 | Write each cross-cutting concern once | Explicit ([ADR 0008](adrs/0008-middleware-pipeline-and-di.md)) |
| 14 | **Exception translation** | `PostgresDocumentRepository` turns psycopg errors into `ServiceUnavailableError`; `ERROR_TABLE` turns typed errors into HTTP | 3, 5 | Driver errors never leak past the adapter; HTTP never leaks into the domain | Recognized |
| 15 | **Dependency injection + composition root** | `create_app(documents, users, realtime, auth, ...)` and `build_use_cases` (`app_factory.py`) | 3, 5 | Tests swap every dependency in one call | Explicit |
| 16 | **Application factory** | `create_app` returns a new Flask app per call | 3 | Each test gets a fresh app | Recognized: the Flask idiom we used for DI |
| 17 | **Layered architecture / Clean Architecture** | `domain/` imports nothing; `application/` imports `domain/` only; `routes.py` imports `application/` only. Enforced by `tests/unit/test_imports.py` | 3–5 | Business rules do not depend on frameworks | Recognized: built layer by layer; the whole is Clean Architecture |
| 18 | **Aggregate (DDD)** | `Document` is the root; `Collaborator`, `AccessLevel` inside; `Version` and users referenced by id | 4 | One consistency boundary for an edit and its permission check | Explicit ([ADR 0009](adrs/0009-document-aggregate-and-permissions.md)) |
| 19 | **Entity and Value Object** | Entities: `Document`, `Version`. Value objects: `Collaborator`, `AccessLevel` (`domain/`) | 4 | Identity where it matters; replace-by-value elsewhere | Explicit |
| 20 | **Rich domain model** | `can_read`, `can_edit`, `can_share`, `can_restore`, `edit`, `share`, `revoke`, `restore` | 4 | Rules in one class, not repeated in handlers | Explicit |
| 21 | **Domain events** | `DocumentCreated`, `DocumentEdited`, `DocumentShared`, `AccessRevoked`, `VersionRestored` (`domain/events.py`); `Document.pull_events()` | 4 | Say what happened without the domain knowing who cares | Explicit |
| 22 | **Append-only snapshot history** (close to Memento) | `versions` table, `Version` (`domain/version.py`); restore creates a new row with `restored_from` | 4 | Complete history that is never destroyed | Recognized as Memento after the fact ([ADR 0010](adrs/0010-snapshot-versioning.md)) |
| 23 | **Data Mapper** | `PostgresDocumentRepository.get` builds a `Document` from rows; `Document` knows nothing about SQL | 3–4 | Domain objects free of persistence code | Recognized |
| 24 | **Use case / Application service** (Command pattern shape) | Eleven classes with `execute(req)` in `application/documents.py`, `sharing.py`, `versions.py` | 5 | Orchestration out of Flask; one class per user action | Explicit ([ADR 0011](adrs/0011-use-cases-dtos-error-envelope.md)) |
| 25 | **DTO** | Frozen request DTOs with `parse()`, response DTOs (`application/dtos.py`) | 5 | No domain object crosses the API | Explicit |
| 26 | **Mapper and Presenter** | `application/mappers.py` (domain → DTO); `presenters.py` (DTO → camelCase JSON) | 5 | A domain rename touches one function; JSON shape decided in one place | Explicit |
| 27 | **Observer / in-process event bus** | `EventDispatcher` (`application/dispatcher.py`); `broadcast_handler`, `audit_handler` (`application/event_handlers.py`) | 5 | Use cases do not know their side effects | Explicit ([ADR 0012](adrs/0012-in-process-event-dispatcher.md)) |
| 28 | **Uniform error envelope** | `ERROR_TABLE` and `envelope()` in `middleware.py`: `{error, code, requestId, details}` | 5 | One error shape, one place | Explicit |
| 29 | **Command–query split at the use-case level** (CQRS's first step) | Commands: `CreateDocument`, `EditDocument`, `ShareDocument`, `RevokeAccess`, `RestoreVersion`. Queries: `ListDocuments`, `GetDocument`, `ListCollaborators`, `ListVersions`, `GetVersion`, `JoinDocument`. `list_for_user` already returns plain rows, not `Document` | 5 | Queries never change state; commands go through the aggregate | Recognized (see Analysis 2) |

### Architecture diagram

Arrows point from the code that depends to the code it depends on.

```
                         Browser (public/editor.html)
                              │ HTTP            ▲ document_updated (Socket.IO)
                              ▼                 │
                    nginx  (upstream app, upstream app_realtime + ip_hash)
                              │
    ┌─────────────────────────┼──────────────────────────────────────────────────────┐
    │ app1 | app2  (identical, stateless)                                              │
    │                         ▼                                                        │
    │  WEB / FLASK      middleware.py ──► AuthService.verify_token                     │
    │                   routes.py ──► dtos.parse() , presenters.py                      │
    │                         │                                                        │
    │ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┼ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ │
    │  APPLICATION            ▼                                                        │
    │                   Use cases ×11 ──► mappers.py                                    │
    │                     │   │   └──────► EventDispatcher ──► broadcast_handler ─┐     │
    │                     │   │                            └─► audit_handler ──► stdout│
    │ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┼ ─ ┼ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┼ ─ ─ ─ │
    │  DOMAIN             │   ▼                                                │     │
    │                     │  Document · Version · Collaborator · events        │     │
    │                     │  (imports nothing)                                 │     │
    │ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┼ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┼ ─ ─ ─ │
    │  PORTS              ▼                                                    ▼     │
    │           DocumentRepository · UserRepository                   RealtimeService│
    │                     ▲  implements                                       ▲     │
    │ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┼ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┼ ─ ─ ─ │
    │  ADAPTERS   PostgresDocumentRepository             SocketIORealtime     │     │
    │             PostgresUserRepository                 (FakeRealtime)            │
    │             (MemoryDocumentRepository, MemoryUserRepository)                 │
    │                                                                              │
    │  COMPOSITION ROOT: app_factory.create_app wires all of the above             │
    └──────────────┼──────────────────────────────────────────┼─────────────────────┘
                   ▼                                          ▼
   PLATFORM    PostgreSQL                                   Redis        Prometheus ─► Grafana
```

**Boundaries that tests enforce** (`tests/unit/test_imports.py`):

- `domain/` imports no framework, no database driver, nothing outside `domain/`.
- `application/` imports no Flask, psycopg or Socket.IO.
- `routes.py` imports nothing from `domain/`, the repositories, real-time or `errors.py`.
- Only `event_handlers.py` calls `broadcast_document`.
- Each library (psycopg, Socket.IO, bcrypt, PyJWT) is imported in exactly one file.

**One boundary not enforced:** authentication. The middleware calls `AuthService` directly, with no
port in between ([ADR 0005](adrs/0005-custom-jwt-auth.md)).

---

## 2. CQRS evaluation

### What already exists

The split is already visible at the use-case level (pattern 29 above):

| Commands (change state) | Queries (read only) |
|---|---|
| `CreateDocument`, `EditDocument`, `ShareDocument`, `RevokeAccess`, `RestoreVersion` | `ListDocuments`, `GetDocument`, `ListCollaborators`, `ListVersions`, `GetVersion`, `JoinDocument` |

Both sides use the same model (`Document`), the same repository (`DocumentRepository`) and the same
PostgreSQL tables. One query already bypasses the domain model: `list_for_user` returns plain rows
(`id`, `title`, `updated_at`, `access`) from a `LEFT JOIN` on `collaborators`, not `Document` objects.
That is a small read model inside the write store.

### What would change with separate models

- **Write side unchanged:** commands keep loading `Document`, calling `edit`, `share`, `restore`, and
  saving through `save_content` with the version check.
- **Read side gets its own store and its own shapes:**

| Read model | Shape | Replaces |
|---|---|---|
| `document_list` | One row per (user, document): `user_id`, `document_id`, `title`, `updated_at`, `access` | The `OR` + `LEFT JOIN` in `list_for_user` |
| `collaborator_view` | Document id → owner and collaborators, emails already filled in | The repeated user lookups in `mappers.collaborator_list` |
| `version_history` | Version metadata with `saved_by_email`, newest first; content in object storage | `list_versions` + `emails_of` |

- **Query use cases read from the read store**; they no longer depend on `DocumentRepository`.

### Where the read model lives and how it stays in sync

- **Where:** at first, separate tables in the same PostgreSQL database, or a read replica. At Stage 2
  (`scaling-roadmap.md`), a separate database or a search engine for the list and history.
- **How:** the domain events already exist. Today `EventDispatcher` runs handlers in-process and loses
  them on a crash ([ADR 0012](adrs/0012-in-process-event-dispatcher.md)). A read model needs every
  event delivered, so the sync path becomes a **transactional outbox**: `save_content` writes the
  events in the same transaction, a relay publishes them to a queue, and **projectors** update the read tables.
- **Events need more data.** `DocumentEdited` carries `document_id`, `user_id`, `occurred_at` and the
  new version, but not the title or `updated_at` the list shows. Either the event grows, or the
  projector reads the write side. Every new read field becomes an event-schema change.

### At what scale it is worth it

The traffic shape argues against CQRS for now. From the roadmap assumptions, at MVP:

```
All requests     ≈ 333/s
Saves (writes)   ≈ 150/s at peak   →  writes are about 45% of requests
```

CQRS pays off when reads far outnumber writes, or when reads need shapes the write schema cannot
serve. A collaborative editor is unusually write-heavy, because autosave runs while people type.

| Stage | Is CQRS worth it? |
|---|---|
| 0. MVP, 1. Growth | No. Every query is an indexed lookup in milliseconds. A read replica (Stage 1) is a cheaper fix with no model change |
| 2. Scale (100K concurrent) | Partly. The list query's `OR` across `documents` and `collaborators` gets costly for users with thousands of shared documents, and history moves out of PostgreSQL anyway. A separate list and history read model is justified |
| New read features | Yes, regardless of scale, for full-text search across documents or an activity feed. Those need shapes the normalized tables do not have |

**The problem CQRS solves that today's design does not:** read shapes that differ from the aggregate
(search, feeds, dashboards), and scaling reads independently of the write primary.

### Eventual consistency in a real-time editor

| Read | Can it lag? | Why |
|---|---|---|
| Opening the editor (`GetDocument`) | **No** | The editor sends the version it loaded as `base_version`. A stale read means every save is a 409 conflict |
| Conflict response (`details.current` from `conflict()` in `application/documents.py`) | **No** | The user merges against it; it must be the real current content |
| Permission checks (`JoinDocument`, `load_readable`) | **No** | A revoked user must lose access at once |
| Document list (`ListDocuments`) | **Yes, seconds** | A new title appearing a second late is fine. One exception: a user who just created a document expects to see it, which needs read-your-own-writes |
| Version history (`ListVersions`) | **Yes, seconds** | Nobody needs the version saved one second ago in the list |
| Live content between users | Already handled | Broadcasts go through Socket.IO, not through a read model |

It stops being acceptable when the lag reaches anything that feeds a write (the base version, the
conflict content) or a security decision (permissions). So **`GetDocument` and every permission check
stay on the write side** even with CQRS. Only the list and history move.

### Verdict: **later**

- **Now:** no. Writes are about 45% of traffic, every query is fast, and the sync path would first need
  a durable outbox we do not have.
- **Next step instead:** a read replica at Stage 1 for list and history queries. Same model, no new code paths.
- **Trigger that changes the answer:** list or history p95 above 200 ms with replicas in place, or a
  product request for search or an activity feed.

---

## 3. Event Sourcing evaluation

### What exists today

Each save writes the whole document twice: an `UPDATE` on `documents` (the current state) and an
`INSERT` into `versions` with the full `content`, in one transaction (`save_content`). Restore copies
an old version's content into a new version with `restored_from` ([ADR 0010](adrs/0010-snapshot-versioning.md)).
Domain events exist (`domain/events.py`), but they are not stored: they live only until the dispatcher
runs, plus one audit line on stdout.

With Event Sourcing, the event log would be the source of truth, and `documents` would become a
projection rebuilt from it.

### Comparison

| Criterion | Snapshots (today) | Event Sourcing |
|---|---|---|
| **Storage size** | Full content per save. A 5 KB document saved 100 times is about 500 KB. Roadmap: ~16 GB/day at MVP | Depends on what an event holds. With full content, the same as today. With a diff per save (~50–200 bytes for a 2-second burst of typing), about 25–100× smaller, plus periodic snapshots |
| **Query performance** | Current document: one row by primary key. Any version: one row by `(document_id, number)` | Current document: read a projection (so CQRS anyway), or replay from the last snapshot. Any version: load a snapshot and apply events after it |
| **Audit trail completeness** | Content per save, `saved_by`, `saved_at`, `restored_from`. **Gap:** sharing and revoking leave no durable record, only a stdout line from `audit_handler` | Complete: every share, revoke, edit and restore is a stored event, in order |
| **Implementation complexity** | One table, one `INSERT`. Already built and tested | Event store, append with expected version, projections and rebuilds, snapshots, event schema upcasting, deletion of personal data from an immutable log |

### Replay cost at high edit volume

Replay cost is the number of events between the last snapshot and the point being read.

| Event granularity | Events per typing user | One hour of one user typing |
|---|---|---|
| Per save (today's debounce) | 0.5/s | ~1,800 events |
| Per keystroke (what OT or CRDT would produce) | ~5/s | ~18,000 events |

Rebuilding a document after a busy hour means applying thousands of events per read. **Snapshots fix
this:** store the full state every N events (for example every 100) and replay only the tail. But a
snapshot every 100 events is a lighter version of what we already store on every save. We would be
adding an event log in front of the snapshots we have, not replacing them.

### OT and CRDT

- **Easier in one way.** OT and CRDT already work with a stream of small operations per document.
  An event log per document, ordered by version, is exactly that stream. OT needs to know which
  operations a client had seen, and per-stream ordering gives that.
- **But Event Sourcing is not what makes OT or CRDT possible.** A CRDT library such as Yjs keeps its
  own update log and its own snapshots. Storing those updates per document is event sourcing of one
  document's content, owned by the editor. It does not require the whole system (sharing, users,
  permissions) to be event-sourced.
- **Harder in another way.** OT transforms operations as they arrive, and the stored events would be the
  transformed ones. Replaying them is correct only with the exact same transform code, which ties the
  event schema to the editor's algorithm forever.

### "What did this document look like at 3 pm last Tuesday?"

**Snapshots, today:**

```sql
SELECT content FROM versions
WHERE document_id = %s AND saved_at <= '2026-11-17 15:00'
ORDER BY number DESC
LIMIT 1;
```

One indexed lookup on the existing primary key, exact to the last save before 3 pm. Saves happen
every pause in typing, so that is at most a few seconds off.

**Event Sourcing:** find the latest snapshot before 3 pm, then replay events up to 3 pm. Exact to the
event, so to the keystroke if events are keystrokes.

**One caution from the roadmap:** the Stage 0 retention policy (hourly after 24 hours, daily after 30
days) makes this answer less exact for older dates. If "exactly at 3 pm last Tuesday" became a product
or legal requirement, that is the case where an event log would win.

### Verdict: **do not adopt**

The product's edit volume already shaped the design: saves are debounced to one per pause, so a full
snapshot per save gives history at the granularity users care about. The read path, which is most of
the traffic and the latency-critical part, is one primary-key read. Event Sourcing would add a
projection on every read, an event schema to keep compatible forever, and replay to manage. The one real
gap, a durable record of sharing and revoking, is closed by an audit table, not by Event Sourcing.

This is the pattern chosen for **pick-never** in Analysis 5, where the full argument is.

---

## 4. Microservices evaluation

Scenario: 30–40 developers in 4–6 squads.

### Proposed services

| Service | Boundary (today's code) | Owns (data) | API contract |
|---|---|---|---|
| **Identity** | `AuthService`, `UserRepository`, `/api/auth/*` | `users` | `POST /register`, `POST /login` → JWT; `GET /users/{id}`; `GET /users?email=`. Publishes `UserRegistered`. Tokens signed with a private key (RS256 instead of today's HS256), so other services verify locally with the public key |
| **Documents** | `Document` aggregate, `application/documents.py`, `application/sharing.py`, `versions` table | `documents`, `collaborators`, `versions` | Today's `/api/documents/*` routes, unchanged for the browser. Internal: `GET /documents/{id}/access?user=` → level. Publishes all five domain events through an outbox |
| **Collaboration (real-time)** | `SocketIORealtime`, `JoinDocument`, the Socket.IO handlers, Redis | Socket.IO rooms and connection state (no database) | WebSocket: `join`, `document_updated`. Consumes `DocumentEdited`, `VersionRestored`, `AccessRevoked` |
| **Audit** | `audit_handler` | `audit_events` (new, durable) | Consumes all events. `GET /documents/{id}/audit` for owners |

**Not extracted: version history.** An edit and its version are written in one transaction today
(`save_content`), and a restore is a write to the document. Splitting them turns one transaction into a
distributed one for no team or scaling benefit. Versions stay inside Documents until the version store
itself needs different infrastructure (Stage 2 object storage). That is an adapter change, not a service.

### Which to extract first: **Collaboration**

| Criterion | Collaboration | Identity | Audit |
|---|---|---|---|
| Different scaling needs | **Strong:** scales by open connections, not requests per second (roadmap Stage 2, break point 3) | Weak: login is ~0.3/s at MVP | Weak |
| Clearest boundary | **Already a port:** `RealtimeService` has one method, `broadcast_document` | Clear, but every service depends on it | Clear |
| Lowest coupling | **Low:** consumes events plus one permission question | High: on every request path | Lowest, but no pressure to move it |

The criterion is **scaling need, backed by an existing boundary**. Audit is easier but has no reason to
move. Collaboration has both.

### Synchronous or asynchronous, per interaction

| Interaction | Style | Why |
|---|---|---|
| Browser → any service (through the gateway) | Sync HTTP | The user waits for the answer |
| Any service verifies a JWT | **Local**, no call | Public-key check, as stateless as today ([ADR 0005](adrs/0005-custom-jwt-auth.md)) |
| Documents: `ShareDocument` finds a user by email | Sync HTTP to Identity | The owner must see "user not found" in the same response |
| Documents: emails in collaborator and version lists (`mappers.collaborator_list`, `emails_of`) | **Async:** a local copy of `id → email`, fed by `UserRegistered` | Calling Identity for every list multiplies latency; a second of staleness for a new user's email is harmless |
| Documents → Collaboration: broadcast after a save | Async event | The save must not wait for, or fail because of, broadcasting. Same rule as today's dispatcher |
| Collaboration: `JoinDocument` permission check | Sync HTTP to Documents, cached briefly, cache cleared by `AccessRevoked` | Permissions must be current at join (Analysis 2) |
| Documents → Audit | Async event | Audit must never slow or fail a save |

### Tracing one flow: saving an edit

**Today, in one process** (`EditDocument.execute`):

```
1. load_readable          → DocumentRepository.get              (permission check inside Document)
2. doc.edit(...)          → version check, new Version, DocumentEdited
3. save_content           → UPDATE documents + INSERT versions  (one transaction)
4. dispatcher.publish     → broadcast_handler, audit_handler    (same process, after the commit)
5. return DocumentDetails
```

**Split across services:**

```
Documents service
  1–2. same as today
  3.   one transaction: UPDATE documents + INSERT versions + INSERT outbox(DocumentEdited)
  5.   respond 200 to the browser
Outbox relay
  4a.  reads the outbox, publishes DocumentEdited to the broker, marks it sent
Collaboration service
  4b.  consumes DocumentEdited → broadcasts document_updated to the room
Audit service
  4c.  consumes DocumentEdited → INSERT audit_events
```

**How consistency is kept:**

- **The outbox makes the save and the event atomic.** If the process dies after the commit, the event
  is still in the outbox, and the relay publishes it later. Today that broadcast is lost
  ([ADR 0012](adrs/0012-in-process-event-dispatcher.md)).
- **Delivery is at least once, so consumers must be idempotent.** The event carries the version number.
  The editor already ignores an update it has seen: `if (doc.version <= version) return;` in
  `public/editor.html`. Audit uses `(document_id, version, event type)` as a unique key.
- **Order per document:** the broker partitions by `document_id`, so events for one document arrive in
  version order.
- **What becomes eventual:** a viewer sees the edit after the relay and broker delay (tens to hundreds
  of ms instead of single-digit ms). That is still within the 500 ms target (NFR2).
- **What stays strong:** the version check and the permission check, both inside the Documents
  transaction, exactly as today.

### New infrastructure needed

| Infrastructure | Why |
|---|---|
| API gateway | One public entry point; routes `/api/auth` and `/api/documents`; replaces nginx's role |
| Message broker (RabbitMQ, or Kafka at Stage 3) | Carries domain events between services |
| Outbox table and relay per publishing service | Atomic save-and-publish |
| Service discovery | Services find each other; built into Kubernetes DNS |
| Distributed tracing (OpenTelemetry) | One request crosses several services. Today's `X-Request-ID` becomes the trace ID |
| Central logs and per-service dashboards | Logs live in many places |
| Contract tests between services | Replace the in-process guarantees that `test_imports.py` gives today |
| A database per service, and a CI/CD pipeline per service | Data ownership; independent deploys |

### Conway's Law with six squads

| Squad | Service it owns | Aligned? |
|---|---|---|
| Identity & Accounts | Identity | Yes |
| Collaboration | Collaboration | Yes |
| Editor core (editing, versions, restore) | Documents | Yes |
| **Sharing & Permissions** | **Documents (part of it)** | **No:** sharing lives inside the `Document` aggregate, because the permission check must be in the same consistency boundary as the edit ([ADR 0009](adrs/0009-document-aggregate-and-permissions.md)) |
| Platform (gateway, broker, observability) | Infrastructure | Yes |
| Web client (`editor.html`) | No service: uses all of them | Expected: a client squad depends on every API |

**The mismatch is Sharing.** Two squads changing one aggregate means shared code review and shared
deploys, which is what microservices were meant to remove. Options: merge Sharing into the Editor core
squad (five squads), or give Sharing ownership of the permission rules as a module inside Documents
(Analysis 5) without a separate service. Splitting the aggregate to match the org chart would break
the boundary that keeps edits safe, so it is rejected.

### When the trade pays off

| Signal | Threshold |
|---|---|
| Team | 30+ developers in 4+ squads, where waiting for one shared deploy blocks squads weekly |
| Deploy cadence | Each squad wants to deploy daily or more, independently |
| Users | Stage 2 (~100K concurrent), where Collaboration's scaling profile already diverges |

**Exception:** Collaboration is worth extracting at Stage 2 for scaling alone, even with a small team.
The full split is worth it only when **team size** forces it. With today's one developer, every
microservice would add network failures, a broker and distributed tracing, and solve no problem we have.

---

## 5. Modular Monolith, and pick-never

### What the modules would be

Today's folders are by **layer** (`domain/`, `application/`, adapters at the root). A modular monolith
cuts by **business capability**, with layers inside each module:

| Module | Contents (moved from today's files) | Owns tables | Public API |
|---|---|---|---|
| `identity` | `AuthService`, `UserRepository` and its adapters | `users` | `register`, `login`, `verify_token`, `find_by_email`, `emails_for(ids)` |
| `documents` | `Document`, `Collaborator`, `AccessLevel`, `Version`, `application/documents.py`, `sharing.py`, `versions.py`, the document repositories | `documents`, `collaborators`, `versions` | The use cases; `access_level(document_id, user_id)` |
| `collaboration` | `RealtimeService`, `SocketIORealtime`, `JoinDocument`, `broadcast_handler` | none | Subscribes to events; `join` |
| `audit` | `audit_handler` | (future `audit_events`) | Subscribes to events |
| `platform` (shared kernel) | `middleware.py`, `metrics.py`, `errors.py`, `EventDispatcher`, `app_factory.py` | none | Used by every module |

### How this differs from "having folders"

| Folders (today) | Modular monolith |
|---|---|
| Any file can import any other file in its layer; `sharing.py` can reach into `versions.py` internals | Each module exposes one public API (for example `documents/api.py`); everything else is private |
| One database, any query can join any tables. `mappers.collaborator_list` and `emails_of` read users from inside document code | Each module owns its tables. No joins across modules; documents asks identity for emails through its public API |
| Rules live in reviewers' heads | Rules are checked in CI. We already have the mechanism: `tests/unit/test_imports.py` enforces layers today, and the same test can enforce "only import `identity.api` from outside `identity`" |
| Modules talk however they like | Modules talk through public calls or events on `EventDispatcher` |

The difference is **enforced boundaries plus data ownership**, not the folder names.

### A step toward microservices, or the same thing with stricter rules?

**A useful step, and not the same thing.**

- **It is a rehearsal.** Every cross-module call becomes visible. If a call would be painful over the
  network (for example a list that needs a user email per row), that shows up while it is still cheap
  to fix. Extracting a module later means replacing an in-process call with HTTP, and
  `EventDispatcher` with a broker. The boundaries do not move.
- **It is not microservices.** One deploy, one process, one database (schema per module), no network
  failures between modules, and a transaction can still span modules when it truly must.
  The operating cost stays a monolith's cost.
- **Its risk:** without enforcement, it decays back into folders. Without the CI check, it is just folders.

For CollabDocs, it fits Stage 1–2 of the roadmap: the team grows past a few developers, Collaboration
gets extracted first (Analysis 4), and the other modules stay in-process until team size forces more.

### Pick-never: **Event Sourcing**

**Choice: for CollabDocs in its current form, we would never adopt Event Sourcing as the system's
persistence model.** Reasons, from this product's numbers and code:

1. **The need it serves is already met, more simply.** Users want "show me the document as it was" and
   "restore it". A full snapshot per save answers both with one primary-key read (Analysis 3).
   Autosave runs once per pause in typing ([ADR 0006](adrs/0006-realtime-socketio-redis.md)), so history
   granularity is already a few seconds.

2. **The edit volume makes the storage argument weak.** Event Sourcing saves space only when events are
   small diffs. Small diffs pay off at keystroke granularity, which we deliberately rejected: it is ten
   times more writes (1,500 vs 150 saves/s at MVP). At save granularity, the cheaper fix for storage is
   a retention policy or diffs for old versions inside the existing `versions` table
   (`scaling-roadmap.md`, Stage 0). Neither needs an event store.

3. **It forces CQRS on us, and Analysis 2 said "later".** With Event Sourcing, the current document
   is a projection. `GetDocument` is the most frequent and most latency-sensitive read, and it must be
   strongly consistent, because its version becomes the next save's `base_version`. We would be
   building projections to get back what `SELECT * FROM documents WHERE id = %s` gives today.

4. **It adds nothing to conflict handling.** Event Sourcing appends with an expected version: the same
   optimistic check as `Document.edit` and `save_content`. The 409 behavior would be identical.

5. **Events become a permanent public contract.** Our domain changed in every phase: Phase 4 added
   collaborators and access levels, Phase 5 changed what handlers receive. With Event Sourcing, every
   old event must replay forever. Each such change would need an upcaster, written and tested against
   all historic event shapes.

6. **Deleting data becomes hard.** Users delete documents, and B2C users can ask to have their personal
   data removed. An immutable log cannot simply delete. It needs crypto-shredding (one key per user,
   destroyed on request) or log rewriting. Today it is a `DELETE`.

7. **It costs availability and attention we do not have.** An event store is another stateful component
   in the SLA product ([ADR 0004](adrs/0004-b2c-market-and-sla.md): 99.65–99.75% against 99.5%), and
   projection rebuilds are a new operational task. The team is one developer.

8. **The real gaps have smaller fixes:**

   | Gap | Fix without Event Sourcing |
   |---|---|
   | Sharing and revoking leave no durable record | An `audit_events` table written by `audit_handler` |
   | Side effects lost on a crash | A transactional outbox ([ADR 0012](adrs/0012-in-process-event-dispatcher.md) revisit) |
   | Version storage growth | Retention policy, diffs for old versions, object storage |

9. **Even the future case does not need it system-wide.** If CollabDocs adopts a CRDT for live
   co-editing, the CRDT's update log is event sourcing of one document's content, owned by the editor
   library. Users, sharing and permissions would still be ordinary rows. So the pattern would stay
   local to one feature, never the system's persistence model.

**What would make us reconsider** (outside "current form"): a legal requirement to reconstruct any
document at any instant, to the keystroke, with an audit trail of every change. That is a B2G-style
need ([ADR 0004](adrs/0004-b2c-market-and-sla.md)), and a different product.

Pick-never produces no code. No branch was created, and no file in `collabdocs/` or `tests/` was changed in Phase 6.
