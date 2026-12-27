# CollabDocs

**A collaborative document editor, built layer by layer.**
Register, create documents, share them as editor or viewer, and watch edits from other people
appear live without refreshing. Every save is versioned, and any version can be restored.

It runs as **two app servers behind nginx**, with **PostgreSQL** for storage, **Redis** for
real-time broadcasts between the servers, and **Prometheus + Grafana** for monitoring, all in Docker Compose.

The project was built in phases. Each phase adds one architectural layer, and each phase
folder runs on its own:

| Phase | Folder | What it adds |
|---|---|---|
| 0–2 | [`1-platform-layer`](1-platform-layer) | One Flask app → Docker, nginx, two replicas, PostgreSQL → auth (JWT), Redis, monitoring |
| 3 | [`2-generic-infrastructure`](2-generic-infrastructure) | Ports and adapters: the code stops depending on PostgreSQL and Socket.IO directly |
| 4 | [`3-domain-layer`](3-domain-layer) | Business rules in plain Python: permissions, sharing, versions, optimistic locking |
| 5 | [`4-application-layer`](4-application-layer/phase5) | **The current system.** Use cases, middleware, events, clean HTTP handlers |
| 6 | [`5-architecture-analysis`](5-architecture-analysis/phase6) | ADRs, architecture analysis and a scaling roadmap |

---

## Architecture

```mermaid
flowchart LR
    B["🖥️ Browser<br/>editor page"]
    N["⚖️ nginx<br/>load balancer"]
    subgraph S["App servers · Flask + Socket.IO"]
        A1["app1"]
        A2["app2"]
    end
    P[("🐘 PostgreSQL<br/>users · documents<br/>collaborators · versions")]
    R[("🔴 Redis<br/>pub/sub only")]
    subgraph MON["Monitoring"]
        M["📈 Prometheus"]
        G["📊 Grafana"]
    end

    B -- "HTTP: JSON + token" --> N
    B <-.->|"WebSocket: live updates"| N
    N -- "round robin" --> A1
    N -- "round robin" --> A2
    A1 -- "SQL" --> P
    A2 -- "SQL" --> P
    A1 <-.->|"pub/sub"| R
    A2 <-.->|"pub/sub"| R
    M -- "scrapes /metrics" --> S
    G -- "queries" --> M

    classDef browser fill:#0ea5e9,stroke:#0369a1,color:#fff
    classDef lb fill:#64748b,stroke:#334155,color:#fff
    classDef app fill:#8b5cf6,stroke:#5b21b6,color:#fff
    classDef db fill:#0f766e,stroke:#134e4a,color:#fff
    classDef redis fill:#dc2626,stroke:#7f1d1d,color:#fff
    classDef mon fill:#f59e0b,stroke:#92400e,color:#fff
    class B browser
    class N lb
    class A1,A2 app
    class P db
    class R redis
    class M,G mon
```

- **nginx** sends normal HTTP requests to the two servers in turn (round robin), and WebSocket
  connections by client IP (`ip_hash`), so a browser stays on the same server.
- **PostgreSQL** is the only place where data is stored.
- **Redis** stores nothing. It only passes broadcasts between the servers: a save on `app1`
  reaches the browsers connected to `app2`.
- **Prometheus** pulls metrics from both servers, and **Grafana** shows them with alerts.

---

## Inside one app server: the layers

A request goes down through the layers. Each layer talks only to the one below it, and the
domain does not even know that a database exists.

```mermaid
flowchart TB
    MW["🟧 Middleware<br/>request id · token check · error mapping · metrics · log line"]
    H["🟪 HTTP & WebSocket handlers<br/>JSON ⇄ request object, nothing else"]
    APP["🟣 Application<br/>one use case per user action"]
    D["🟩 Domain<br/>business rules in plain Python"]
    I["🟦 Infrastructure<br/>ports (interfaces) and adapters"]
    EXT[("PostgreSQL · Redis · Socket.IO")]

    MW --> H --> APP --> D
    APP --> I --> EXT

    classDef mw fill:#f59e0b,stroke:#92400e,color:#fff
    classDef h fill:#ec4899,stroke:#9d174d,color:#fff
    classDef app fill:#8b5cf6,stroke:#5b21b6,color:#fff
    classDef d fill:#10b981,stroke:#065f46,color:#fff
    classDef i fill:#3b82f6,stroke:#1e3a8a,color:#fff
    classDef ext fill:#0f766e,stroke:#134e4a,color:#fff
    class MW mw
    class H h
    class APP app
    class D d
    class I i
    class EXT ext
```

| Layer | What it does | Why it is needed | Without it |
|---|---|---|---|
| **Middleware**<br/>`middleware.py` | Runs around every HTTP request: gives it an id and a timer, checks the token, turns any error into one JSON shape, records the duration for Prometheus, writes one log line | The shared work is written once, not in every handler | Forget the token check in one handler, and there is a security hole |
| **Handlers**<br/>`routes.py`, `socketio_realtime.py` | Read the URL and JSON, check their shape, pack a request object, call a use case, return JSON with a status code | The logic is not tied to HTTP, so WebSocket can use the same use case | Business rules mixed into HTTP code and copied into every entrance |
| **Application**<br/>`application/` | One class per action (`EditDocument`, `ShareDocument`, `RestoreVersion`…): load, let the domain decide, save, and only then publish events | The order of steps lives in one place | Some entrance eventually broadcasts before the save |
| **Domain**<br/>`domain/` | The `Document` object and its rules: who may read, edit and share; an edit on an old version is rejected; a new version is built | Every rule in one place, testable without a database | Rules scattered; a fix in one place misses the others |
| **Infrastructure**<br/>`infrastructure/` | `DocumentRepository` and its PostgreSQL adapter, Socket.IO + Redis realtime, auth, metrics | The inner layers never know which technology is behind them | The rules depend on PostgreSQL and cannot be tested without it |

**Who checks what when a save arrives**

| Who | Checks | When |
|---|---|---|
| Domain | May this user edit? Is the base version the one it loaded? | Before anything is written |
| Database (through the repository adapter) | Is the stored document still at that version right now? | At the moment of writing |
| Application | Turns either "no" into one `409` with the current document, and publishes nothing | After both |

---

## One edit, end to end

The page saves by itself 2 seconds after the user stops typing (or when **Save** is clicked).

```mermaid
sequenceDiagram
    autonumber
    participant A as 🖥️ Alice
    participant H as Middleware + handler
    participant UC as EditDocument
    participant D as Document
    participant DB as PostgreSQL
    participant R as Redis
    participant Bob as 🖥️ Bob

    A->>H: PUT /api/documents/ID<br/>token + content + version 4
    Note over H: through nginx to app1<br/>request id, token → user id
    H->>UC: EditDocumentRequest
    UC->>DB: load (repository)
    DB-->>UC: rows → Document
    UC->>D: can_read, then edit(text, 4)
    D-->>UC: version 5 + DocumentEdited
    UC->>DB: UPDATE where version = 4<br/>+ INSERT version row (1 transaction)
    DB-->>UC: 1 row updated
    UC->>R: publish document_updated
    R-->>Bob: to every server, then WebSocket
    UC-->>H: document details
    H-->>A: 200 + JSON<br/>X-Request-ID · X-Response-Time
```

<details>
<summary><b>The real request and responses</b></summary>

**Request**
```http
PUT /api/documents/5951b727-...
Authorization: Bearer eyJhbGciOi...
Content-Type: application/json

{"content": "Hello world", "version": 4}
```

**200 OK**
```json
{
  "access": "owner",
  "content": "Hello world",
  "createdAt": "2026-12-23T11:36:11Z",
  "id": "5951b727-...",
  "title": "My document",
  "updatedAt": "2026-12-24T09:08:53Z",
  "version": 5
}
```

**Every other tab in the room receives (WebSocket)**
```json
["document_updated", {"id": "5951b727-...", "content": "Hello world", "version": 5, "...": "..."}]
```

**409 Conflict**: someone saved first from the same version
```json
{
  "code": "conflict",
  "error": "document was changed by someone else",
  "details": {"current": {"content": "…", "version": 5}},
  "requestId": "f9b07c9f-..."
}
```

| Status | Decided by | When |
|---|---|---|
| `401` | Middleware | No token, or a bad or expired one |
| `400` | Request object | `version` is not an integer, or `content` is missing |
| `404` | Application, after asking the domain | The document does not exist, or the user may not read it |
| `403` | Domain | A viewer tries to save |
| `409` | Domain or database | Someone saved first from the same version |

</details>

---

## Run it

You need only **Docker** with the Compose plugin.

```bash
git clone https://github.com/OsnatYamtza/CollabDocs.git
cd CollabDocs/4-application-layer/phase5
docker compose up -d --build
```

| What | Where |
|---|---|
| The app | http://localhost |
| Grafana dashboard | http://localhost:3000 |
| Prometheus alerts | http://localhost:9090/alerts |
| Status of every container | `docker compose ps` |
| Logs (one JSON line per request) | `docker compose logs -f app1 app2` |

Stop with `docker compose down`. **Never use `docker compose down -v`**: it deletes the database volume.

## Tests

| Tests | Command |
|---|---|
| Unit tests (in memory, no stack, no network) | `docker compose --profile test run --rm unit` |
| API, auth, real-time and sharing (stack must be running) | `docker compose --profile test run --rm tests` |
| Load test (k6: 100 users, 1 save/second each, p95 < 200 ms) | `docker compose --profile test run --rm load` |

## Tech stack

Python · Flask · Flask-SocketIO · gunicorn · PostgreSQL · Redis · nginx · Docker Compose ·
Prometheus · Grafana · pytest · k6
