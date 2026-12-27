# CollabDocs Phase 1 — Spec

Phase 1 moves CollabDocs from Phase 0's local-files starter to a real platform: state outlives
the runtime, concurrent writes do not lose data, the environment is reproducible, and an operator
can see system health. The reasons behind every choice below are in `phase1-decisions.md`.
Build exactly what this spec describes; do not add anything from the Out of scope list.

## 1. Technology stack

| Component | Choice | Change from Phase 0 |
|---|---|---|
| Server language | Python 3.12 | same |
| Web framework | Flask | same |
| Production server | gunicorn, **1 worker with 8 threads** (`--workers 1 --threads 8`) | new — replaces `app.run()` |
| Database | PostgreSQL 16 | new — replaces JSON files |
| Database driver | psycopg 3 | new |
| Load balancer | nginx 1.27 | new |
| Orchestration | Docker Compose | new |
| Frontend | Plain HTML, CSS and JavaScript (no framework) | same |
| API tests | pytest + requests | new |
| Load test | k6 | new |

One worker with threads (not several workers) is required: `/metrics` keeps its counters in
process memory, and all threads must share the same counters.

Pinned versions (never `latest`):

| Item | Version |
|---|---|
| App base image | `python:3.12-slim` |
| Database image | `postgres:16` |
| Load balancer image | `nginx:1.27` |
| Load test image | `grafana/k6:0.54.0` |
| `requirements.txt` | `flask==3.0.3`, `gunicorn==23.0.0`, `psycopg[binary]==3.2.3` |
| `tests/requirements.txt` | `pytest==8.3.3`, `requests==2.32.3` |

## 2. File layout

```
architecture_project/
├── phase0-spec.md          # existing, unchanged
├── phase1-decisions.md     # existing, unchanged
├── phase1-spec.md          # this file
├── PROGRESS.md             # existing
├── README.md               # new
├── docker-compose.yml      # new
├── Dockerfile              # new — app image
├── nginx.conf              # new
├── init.sql                # new — creates the table
├── requirements.txt        # changed — pinned, adds gunicorn and psycopg
├── .gitignore              # changed — remove data/ (no longer used)
├── app.py                  # changed
├── public/
│   ├── index.html          # unchanged
│   └── editor.html         # changed
└── tests/                  # new
    ├── Dockerfile          # test-runner image
    ├── requirements.txt
    ├── test_api.py
    ├── recreate.sh
    └── load.js
```

- The app is served at **`http://localhost`** (nginx on port 80). Only nginx is exposed to the host.
- Phase 0 documents in `data/documents/` are **not migrated**. Phase 1 starts with an empty database.
  `app.py` no longer reads or writes `data/`.

## 3. Database

`init.sql` creates the only table. PostgreSQL runs it automatically on first start
(mounted into `/docker-entrypoint-initdb.d/`).

```sql
CREATE TABLE documents (
    id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    title       TEXT        NOT NULL,
    content     TEXT        NOT NULL DEFAULT '',
    version     INTEGER     NOT NULL DEFAULT 1,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX documents_updated_at_idx ON documents (updated_at DESC);
```

- PostgreSQL generates `id`, `version`, `created_at` and `updated_at` defaults; the app sends only the title on create.
- Column names are snake_case in SQL; API JSON stays camelCase (`createdAt`, `updatedAt`), as in Phase 0.
- Timestamps are returned in the API as ISO 8601 UTC strings, e.g. `2026-11-09T10:30:00Z`.
- Connection settings come from the `DATABASE_URL` environment variable.
  Open a connection per request with a short connect timeout; no pool, no ORM.

## 4. API

Same four routes and URLs as Phase 0, plus two new routes. JSON in and out.

| Action | Method & route | Request body | Success response |
|---|---|---|---|
| List documents | `GET /api/documents` | — | `200` + `[{id, title, updatedAt}]`, sorted by `updatedAt`, newest first |
| Create document | `POST /api/documents` | `{"title": "..."}` | `201` + `{id, title, content, version, createdAt, updatedAt}` (`version` is `1`, `content` is `""`) |
| Get document | `GET /api/documents/<id>` | — | `200` + `{id, title, content, version, createdAt, updatedAt}` |
| Update document | `PUT /api/documents/<id>` | `{"content": "...", "version": 3}` | `200` + full updated document (`version` + 1) |
| Health | `GET /healthz` | — | see section 6 |
| Metrics | `GET /metrics` | — | see section 6 |

### Update with optimistic locking

The update is a single statement:

```sql
UPDATE documents
SET content = %s, version = version + 1, updated_at = now()
WHERE id = %s AND version = %s
RETURNING id, title, content, version, created_at, updated_at;
```

If no row is returned, check whether the document exists: if not → `404`; if it does → `409`.

### Errors

| Code | When | Body |
|---|---|---|
| `400` | Create with a missing or empty (whitespace-only) title | `{"error": "..."}` |
| `400` | Update with a missing `content`, or a missing / non-integer `version` | `{"error": "..."}` |
| `404` | `id` is not a valid UUID, or the document does not exist | `{"error": "..."}` |
| `409` | Update with a `version` that no longer matches | `{"error": "document was changed by someone else", "current": {full current document}}` |
| `503` | PostgreSQL is unreachable (any API route) | `{"error": "database unavailable"}` |

Rules:

- The title is set once on create and **cannot be changed**. `PUT` updates `content` only.
- An empty `content` (`""`) is valid.
- A database failure must return `503`, never crash the process.

## 5. Frontend

### `public/index.html`

Unchanged.

### `public/editor.html`

1. On load, keep the document's `version` from `GET /api/documents/<id>`.
2. "Save" sends `PUT` with `{content, version}`. On `200`, store the new `version` and show "Saved", as in Phase 0.
3. Saving still happens **only** on the "Save" button. No autosave.
4. On `409`:
   - Show a yellow warning bar:
     "This document was changed by someone else. Your text was NOT saved. Copy what you need, then load the latest version."
     with a **"Load latest version"** button.
   - Keep the user's text in the editor textarea, unchanged.
   - Below it, show a read-only box labelled "Latest saved version" containing `current.content` from the response.
   - Do **not** update the stored `version`. Further saves keep returning `409` until the user clicks the button.
   - "Load latest version" replaces the textarea with `current.content`, stores `current.version`,
     and hides the warning bar and the read-only box.
5. On `503`: show "Server unavailable. Your text was not saved. Try again." Keep the text in the textarea.

All UI text stays in English.

## 6. Observability

### Logging

One JSON line per request to stdout:

```json
{"time": "2026-11-09T10:30:00Z", "level": "info", "instance": "app1",
 "method": "PUT", "path": "/api/documents/3f2a...", "status": 409, "duration_ms": 4}
```

| Case | `level` | Extra fields |
|---|---|---|
| 2xx and 4xx responses | `info` | — |
| 5xx responses | `error` | `error`: short description, e.g. `"database unreachable"` |

- Successful `/healthz` requests are **not** logged (Docker calls it every 10 seconds). Failed ones are.
- `instance` comes from the `INSTANCE_NAME` environment variable.

### `GET /healthz`

Runs `SELECT 1` against PostgreSQL with a 1-second timeout.

| State | Code | Body |
|---|---|---|
| Database reachable | `200` | `{"status": "healthy", "db": "ok", "instance": "app1"}` |
| Database unreachable | `503` | `{"status": "unhealthy", "db": "unreachable", "instance": "app1"}` |

### `GET /metrics`

In-process counters, shared by all threads (protect updates with a lock).

```json
{
  "instance": "app1",
  "uptime_seconds": 3600,
  "requests_total": 12000,
  "errors_5xx_total": 3,
  "conflicts_409_total": 17,
  "latency_ms": {"p50": 4, "p95": 12}
}
```

- `p50` and `p95` are computed over the last 1,000 requests.
- Counters reset when the instance restarts. That is expected.

## 7. Infrastructure

### `docker-compose.yml`

| Service | Image | Exposed to host | Notes |
|---|---|---|---|
| `nginx` | `nginx:1.27` | port `80:80` | mounts `nginx.conf`; `restart: always`; depends on `app1`, `app2` |
| `app1` | built from `Dockerfile` | no (port 8000 internal) | `INSTANCE_NAME=app1`; `DATABASE_URL`; `restart: always`; healthcheck on `/healthz` |
| `app2` | built from `Dockerfile` | no (port 8000 internal) | identical to `app1` with `INSTANCE_NAME=app2` |
| `postgres` | `postgres:16` | no | volume `pgdata:/var/lib/postgresql/data`; mounts `init.sql`; `restart: always`; healthcheck with `pg_isready` |
| `tests` | built from `tests/Dockerfile` | no | `profiles: ["test"]`; `BASE_URL=http://nginx`; runs `pytest` |
| `load` | `grafana/k6:0.54.0` | no | `profiles: ["test"]`; mounts `tests/load.js`; runs `k6 run` against `http://nginx` |

- `app1` and `app2` use `depends_on: postgres: condition: service_healthy`.
- App healthcheck: call `http://localhost:8000/healthz` every 10 s, 3 retries. `python:3.12-slim` has no curl,
  so use a one-line Python `urllib` call.
- The named volume `pgdata` is declared at the bottom of the file.
- The PostgreSQL user, password and database (`collabdocs` / `collabdocs` / `collabdocs`) are written
  directly in the Compose file. PostgreSQL is not exposed to the host.

### `Dockerfile` (app)

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
COPY public/ public/
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--bind", "0.0.0.0:8000", "app:app"]
```

### `nginx.conf`

- `upstream` with `app1:8000` and `app2:8000`, round-robin.
- If one instance fails to answer, nginx passes the request to the other
  (`proxy_next_upstream error timeout http_502`).

### `README.md`

Must contain, in this order:

1. **Prerequisites:** Docker (with Compose) and git. Nothing else.
2. **Install and run:**
   ```bash
   git clone <repo>
   cd architecture_project
   docker compose up -d --build
   ```
   Then open `http://localhost`.
3. **Stop:** `docker compose down`.
4. **Warning:** never run `docker compose down -v` — it deletes the `pgdata` volume and all documents.
5. **Check health:** `docker compose ps`, `curl http://localhost/healthz`, `docker compose logs`,
   and how to read each instance's metrics directly
   (`docker compose exec app1 python -c "..."` calling `http://localhost:8000/metrics`, same for `app2`).
6. **Run the tests:** the three commands from section 8.

## 8. Tests

All tests run without Python on the host: only Docker, plus bash and curl for `recreate.sh`.

| File | Tool | How to run |
|---|---|---|
| `tests/test_api.py` | pytest + requests, against `BASE_URL` | `docker compose --profile test run --rm tests` |
| `tests/recreate.sh` | bash + curl + docker compose | `./tests/recreate.sh` |
| `tests/load.js` | k6 | `docker compose --profile test run --rm load` |

The stack must be running (`docker compose up -d`) before any test is run.

### Coverage — every acceptance criterion has at least one test

| Acceptance criterion | Test | File |
|---|---|---|
| 1 — Deploy to a clean machine (FR1, NFR5) | After `up`: `/healthz` returns 200 and `/` returns the list page. Timing the 10-minute deploy on a clean machine is manual, following the README | `test_api.py` + manual |
| 2 — State survives runtime recreation (FR2) | Create a document → `docker compose down` → `docker compose up -d` → wait for healthy → document and content are unchanged | `recreate.sh` |
| 3 — Concurrent saves do not silently lose content (FR3) | Two `PUT`s sent **at the same time** with the same `version`: exactly one gets `200`, the other `409`, and the stored content equals the winner's. Also: a `PUT` with a stale `version` returns `409` with `current` | `test_api.py` |
| 4 — Health detects storage unavailable (FR4) | `/healthz` returns 200. Then `docker compose stop postgres` → `/healthz` returns 503 → `docker compose start postgres` → back to 200 | `test_api.py` (healthy) + `recreate.sh` (storage down) |
| 5 — Load test (NFR1, NFR2) | 100 virtual users, each creates its own document, then sends 1 `PUT` per second for 60 seconds. Thresholds: 0 failed requests, p95 < 200 ms. k6 exits non-zero if a threshold fails | `load.js` |
| 6 — Automated suite covering FR1–FR4 | All of the above | — |

`test_api.py` also covers the basic API: create (201), get, list order, update (200, version + 1),
400 on empty title and missing version, 404 on unknown and invalid id.

In the load test, each virtual user writes to **its own** document, so that `409` conflicts are not
counted as failures. Each `PUT` uses the `version` returned by the previous one.

## 9. Out of scope

Do **not** add any of the following, even if it seems helpful:

- Any abstraction around storage: no Repository pattern, no service layer, no ORM (e.g. SQLAlchemy).
  Route handlers run SQL directly through psycopg. (Phase 3)
- Authentication or users. (Phase 2)
- Real-time sync between tabs. (Phase 2)
- Automatic merging of conflicting saves. Conflicts return `409`.
- Autosave in the UI. The Save button stays.
- Any cache (in-process, Redis, CDN).
- Third-party monitoring, alerting, Prometheus, Grafana, central log collection, tracing. (Phase 2)
- Cloud resources, Terraform, Kubernetes.
- A migrations tool.
- Migrating Phase 0 documents.
- Deleting or renaming documents.
- Frontend frameworks or libraries.

## Done when

| # | Criterion | How to verify |
|---|---|---|
| 1 | The app deploys to a clean machine following only the README, in < 10 minutes (FR1, NFR5) | Manual, with a timer |
| 2 | After stopping and recreating the containers, all documents and their content are present (FR2) | `./tests/recreate.sh` |
| 3 | Two simultaneous saves to the same document do not silently lose content (FR3) | `docker compose --profile test run --rm tests` |
| 4 | The health signal returns "healthy" when up and detects when storage is unavailable (FR4) | `tests` + `./tests/recreate.sh` |
| 5 | 100 concurrent virtual users, 1 write/sec each, 60 seconds: no errors, p95 < 200 ms (NFR1, NFR2) | `docker compose --profile test run --rm load` |
| 6 | An automated test suite exists, runs from a clean checkout, and covers FR1–FR4 | All commands above pass |
