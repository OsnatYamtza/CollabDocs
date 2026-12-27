# CollabDocs Phase 2 — Spec

Phase 2 adds identity, real-time synchronization, and operational visibility to the Phase 1 platform.
The reasons behind every choice below are in `phase2-decisions.md`.
Build exactly what this spec describes; do not add anything from the Out of scope list.
Everything in `phase1-spec.md` still applies unless this spec changes it.

## 1. Technology stack

| Component | Choice | Change from Phase 1 |
|---|---|---|
| Server | Python 3.12, Flask, psycopg 3 | same |
| Production server | gunicorn, **1 worker with 1000 threads** | changed — more threads, because each open real-time connection holds a thread |
| Passwords | bcrypt, cost factor 9 | new |
| Tokens | JWT (PyJWT), HS256 | new |
| Real-time | Flask-SocketIO (threading mode) + simple-websocket | new |
| Real-time message bus | Redis 7 (pub/sub only, no persistence) | new |
| Browser real-time client | Socket.IO client 4.7.5, served from `public/vendor/` | new |
| Metrics for Prometheus | prometheus-client | new |
| Monitoring | Prometheus + Grafana, self-hosted | new |
| Frontend | Plain HTML, CSS and JavaScript (no framework) | same |
| Tests | pytest + requests, python-socketio client, k6, bash | adds the Socket.IO client |

Still **one** worker: the Phase 1 JSON `/metrics` and the prometheus-client counters live in process memory.

Pinned versions (never `latest`):

| Item | Version |
|---|---|
| `requirements.txt` | `flask==3.0.3`, `gunicorn==23.0.0`, `psycopg[binary]==3.2.3`, `bcrypt==4.2.0`, `PyJWT==2.9.0`, `flask-socketio==5.4.1`, `simple-websocket==1.1.0`, `redis==5.1.1`, `prometheus-client==0.21.0` |
| `tests/requirements.txt` | `pytest==8.3.3`, `requests==2.32.3`, `python-socketio[client]==5.11.4` |
| Redis image | `redis:7.4` |
| Prometheus image | `prom/prometheus:v2.54.1` |
| Grafana image | `grafana/grafana:11.2.0` |
| Socket.IO browser client | `https://cdn.socket.io/4.7.5/socket.io.min.js`, downloaded once and committed as `public/vendor/socket.io.min.js` |

## 2. File layout

```
architecture_project/
├── phase2-decisions.md         # existing, unchanged
├── phase2-spec.md              # this file
├── README.md                   # changed
├── docker-compose.yml          # changed — adds redis, prometheus, grafana
├── Dockerfile                  # changed — 1000 threads
├── nginx.conf                  # changed — WebSocket proxy for /socket.io/
├── init.sql                    # changed — users table, owner_id (fresh installs)
├── phase2-migrate.sql          # new — upgrades an existing Phase 1 database, run once
├── requirements.txt            # changed
├── app.py                      # changed
├── public/
│   ├── login.html              # new
│   ├── index.html              # changed
│   ├── editor.html             # changed
│   └── vendor/
│       └── socket.io.min.js    # new — pinned client, committed
├── prometheus/
│   ├── prometheus.yml          # new — scrape config
│   └── alerts.yml              # new — the 5xx alert rule
├── grafana/
│   ├── provisioning/
│   │   ├── datasources/prometheus.yml   # new
│   │   └── dashboards/dashboards.yml    # new
│   └── dashboards/collabdocs.json       # new — the dashboard
└── tests/
    ├── requirements.txt        # changed
    ├── test_api.py             # changed — sends credentials; new auth and isolation tests
    ├── test_realtime.py        # new
    ├── recreate.sh             # changed — registers and logs in first
    ├── monitoring.sh           # new
    └── load.js                 # changed — registers users; adds a login scenario
```

## 3. Database

### `init.sql` (fresh installs)

```sql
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

CREATE INDEX documents_owner_updated_idx ON documents (owner_id, updated_at DESC);
```

### `phase2-migrate.sql` (existing Phase 1 database)

`init.sql` runs only when the volume is empty, so an existing `pgdata` volume is upgraded once with:

```sql
CREATE TABLE IF NOT EXISTS users ( ...same as above... );
ALTER TABLE documents ADD COLUMN IF NOT EXISTS owner_id UUID REFERENCES users(id);
DROP INDEX IF EXISTS documents_updated_at_idx;
CREATE INDEX IF NOT EXISTS documents_owner_updated_idx ON documents (owner_id, updated_at DESC);
```

- Phase 1 documents keep `owner_id = NULL` and are visible to **no** user. They are not deleted.
- `owner_id` is nullable only for those legacy rows. The app always sets it on create.
- Emails are stored lower-cased and trimmed.

## 4. API

### Authentication routes (new)

| Action | Method & route | Request body | Success | Errors |
|---|---|---|---|---|
| Register | `POST /api/auth/register` | `{"email": "...", "password": "..."}` | `201` + `{"token": "...", "user": {"id", "email"}}` | `400` invalid email (no `@`) or password shorter than 8 characters; `409` email already registered |
| Log in | `POST /api/auth/login` | `{"email": "...", "password": "..."}` | `200` + `{"token": "...", "user": {"id", "email"}}` | `401` `{"error": "invalid email or password"}` (same message for unknown email and wrong password) |
| Log out | `POST /api/auth/logout` | — (token in header) | `204` | `401` if no valid token |
| Current user | `GET /api/auth/me` | — (token in header) | `200` + `{"id", "email"}` | `401` |

### Token rules

- The token is a JWT signed with HS256 using the `JWT_SECRET` environment variable (same value on every instance).
- Claims: `sub` (user id), `email`, `exp` = issue time + **24 hours**.
- Clients send it as `Authorization: Bearer <token>`.
- **Logout is client-side:** the server returns `204` and the browser deletes the token.
  The token stays technically valid until `exp`. There is no server-side revocation list (see `phase2-decisions.md`, Decision 2).
- Passwords are hashed with bcrypt, cost factor 9 (cost 10 failed NFR1 under load). The plain password is never stored or logged.

### Document routes (changed)

Same routes, bodies, and responses as Phase 1, with these changes:

| Change | Detail |
|---|---|
| Credentials required | Every `/api/documents` route requires a valid token |
| Ownership on create | `POST` sets `owner_id` to the token's user |
| Ownership on read and write | `GET` list returns only the user's documents; `GET` and `PUT` on a document owned by someone else return `404` (not `403`, so other users' document ids are not revealed) |
| SQL | Every document query adds `AND owner_id = %s` (list: `WHERE owner_id = %s`) |
| Broadcast | After a successful `PUT` (`200`), the updated document is broadcast to the document's real-time room (section 5) |

There is still no delete route; `DELETE` on a document returns Flask's default `405`.

`/healthz`, `/metrics` and the static pages do **not** require a token.

### Errors (added to Phase 1's table)

| Code | When | Body |
|---|---|---|
| `401` | Missing, malformed, expired or wrongly signed token on a protected route | `{"error": "authentication required"}` |
| `401` | Wrong email or password on login | `{"error": "invalid email or password"}` |
| `409` | Register with an existing email | `{"error": "email already registered"}` |
| `500` | Any unhandled exception | `{"error": "internal error"}` — logged and counted (section 7) |

`401` must be distinguishable from `404` and `409` by status code alone (acceptance criterion 2).

## 5. Real-time

Flask-SocketIO runs inside the same Flask app, at the default path `/socket.io/`,
with `async_mode="threading"` and `message_queue` set to the `REDIS_URL` environment variable.

### Connection

- The client connects with the token in the Socket.IO auth payload: `io({ auth: { token } , transports: ["websocket"] })`.
- On `connect`, the server verifies the token. Missing or invalid → refuse the connection
  (`raise ConnectionRefusedError("unauthorized")`).

### Events

| Direction | Event | Payload | Behavior |
|---|---|---|---|
| client → server | `join` | `{"documentId": "..."}` | If the document exists and is owned by this user, add the socket to room `doc:<id>` and reply (ack) `{"ok": true}`. Otherwise reply `{"ok": false, "error": "document not found"}` and do not join |
| server → room | `document_updated` | full document JSON, as returned by `PUT` | Sent to room `doc:<id>` after every successful `PUT` on that document |

- Broadcasts go only to the document's room, never to all sockets (acceptance criterion 6).
- The `PUT` handler emits through the Redis message queue, so viewers connected to the other instance receive it too.
- A socket can join several rooms; leaving the page closes the socket.

### Save cadence and conflicts

- Conflicts keep Phase 1 semantics: `version` + `409`. No merging.
- The editor saves automatically **2 seconds after the last keystroke** (debounce). The Save button stays.

## 6. Frontend

All UI text stays in English. The token is stored in `localStorage` under the key `token`.

### `public/login.html` (new)

- Email and password fields, a **"Log in"** button and a **"Register"** button.
- On success, store the token and go to `/`.
- On failure, show the error message from the response under the form.

### `public/index.html` (changed)

- If there is no token, go to `login.html`.
- Send `Authorization: Bearer <token>` with every API call.
- Show the user's email (from `GET /api/auth/me`) and a **"Log out"** button at the top.
  "Log out" calls `POST /api/auth/logout`, deletes the token, and goes to `login.html`.
- On any `401`, delete the token and go to `login.html`.

### `public/editor.html` (changed)

Phase 1 behavior stays (version, 409 bar, "Load latest version", 503 message), plus:

1. If there is no token, go to `login.html`. Send the token with every API call; on `401`, go to `login.html`.
2. Load `vendor/socket.io.min.js`, connect with the token, and emit `join` with the document id.
3. **Autosave:** after 2 seconds without typing, save as if "Save" were clicked. The Save button stays.
4. On `document_updated` with a `version` higher than the editor's:
   - If the textarea has **no unsaved changes**, replace its text with the received content and store the new `version`.
   - If it **has unsaved changes**, show the Phase 1 conflict bar and "Latest saved version" box with the received document,
     exactly as on a `409`.
5. On `document_updated` with a `version` equal to or lower than the editor's (e.g. its own save), ignore it.
6. Show a small status next to the title: "Live" when connected, "Offline" when disconnected.

## 7. Monitoring

Phase 1 JSON logs, `/healthz`, and JSON `/metrics` stay **unchanged** (the Phase 1 test reads `/metrics` as JSON).

### `GET /prometheus` (new)

Prometheus-format metrics from prometheus-client, served on each instance. No token required.

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | `method`, `status` (no path label) |
| `http_request_duration_seconds` | histogram | `method` |
| `app_exceptions_total` | counter | `exception` (class name) |
| `realtime_connections` | gauge | — |

- Updated in the same `after_request` hook that updates the Phase 1 counters.
- Requests to `/prometheus` itself are not counted or logged.
- An `errorhandler(Exception)` (letting Werkzeug `HTTPException`s like 404 and 405 pass through) returns
  `500 {"error": "internal error"}`, increments `app_exceptions_total`, and logs a JSON line with `level: error`
  and `error` set to the exception class and message.

### `prometheus/prometheus.yml`

- `scrape_interval: 15s`, `evaluation_interval: 15s`.
- Scrapes `app1:8000` and `app2:8000` directly (not through nginx), path `/prometheus`.
- Loads `alerts.yml`.

### `prometheus/alerts.yml`

```yaml
groups:
  - name: collabdocs
    rules:
      - alert: High5xxRate
        expr: |
          sum(rate(http_requests_total{status=~"5.."}[1m]))
            / sum(rate(http_requests_total[1m])) >= 0.01
        for: 1m
        labels:
          severity: critical
        annotations:
          summary: "5xx error rate is at least 1% over the last minute"
```

Worst-case detection ≈ 1 min window + 1 min `for` + 30 s scrape/evaluation ≈ 2.5 min (NFR3 limit: 5 min).

### Grafana

- Datasource `Prometheus` (`http://prometheus:9090`) and dashboard `CollabDocs` are provisioned from files; no manual setup.
- Anonymous access enabled with the Viewer role, so the dashboard opens without logging in.
- Dashboard panels:

| Panel | Query (summary) |
|---|---|
| Request rate | `sum(rate(http_requests_total[1m]))` |
| 5xx error rate (%) | 5xx rate ÷ total rate × 100, with a threshold line at 1% |
| Application exceptions | `sum(increase(app_exceptions_total[5m])) by (exception)` |
| p95 latency | `histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket[5m])) by (le))` |
| Real-time connections | `sum(realtime_connections)` |
| Firing alerts | `ALERTS{alertstate="firing"}` |

## 8. Infrastructure

### `docker-compose.yml` (changes)

| Service | Image | Exposed to host | Notes |
|---|---|---|---|
| `app1`, `app2` | built from `Dockerfile` | no | add `JWT_SECRET` and `REDIS_URL=redis://redis:6379`; also depend on `redis` healthy |
| `redis` | `redis:7.4` | no | no volume (pub/sub only); `restart: always`; healthcheck `redis-cli ping` |
| `prometheus` | `prom/prometheus:v2.54.1` | `9090:9090` | mounts `prometheus/`; `restart: always` |
| `grafana` | `grafana/grafana:11.2.0` | `3000:3000` | mounts `grafana/provisioning` and `grafana/dashboards`; anonymous Viewer access; `restart: always` |

- `JWT_SECRET` is written directly in the Compose file, like the database password in Phase 1.
- nginx, postgres, the volume, and the `tests` and `load` services stay as in Phase 1.

### `Dockerfile`

Same as Phase 1, plus `public/vendor/`, and the command becomes:

```dockerfile
CMD ["gunicorn", "--workers", "1", "--threads", "1000", "--bind", "0.0.0.0:8000", "app:app"]
```

### `nginx.conf`

- Regular traffic: unchanged (round-robin over `app1` and `app2`, `proxy_next_upstream`).
- `location /socket.io/`: a second upstream with the same two servers and `ip_hash` (sticky),
  WebSocket upgrade headers (`Upgrade`, `Connection "upgrade"`, `proxy_http_version 1.1`),
  and `proxy_read_timeout 3600s`.

### `README.md` (additions)

1. **Use the app:** open `http://localhost`, register, then create documents.
2. **Upgrading an existing Phase 1 install:** run once
   `docker compose exec -T postgres psql -U collabdocs -d collabdocs < phase2-migrate.sql`.
   Phase 1 documents stay in the database but belong to no user.
3. **Monitoring:** Grafana at `http://localhost:3000` (dashboard "CollabDocs"), Prometheus at
   `http://localhost:9090` (alerts at `/alerts`).
4. **Run the tests:** the commands from section 9.

## 9. Tests

All tests run with only Docker, plus bash and curl for the shell scripts. The stack must be running first.

| File | Tool | How to run |
|---|---|---|
| `tests/test_api.py` | pytest + requests | `docker compose --profile test run --rm tests` |
| `tests/test_realtime.py` | pytest + python-socketio client | same command (runs with `test_api.py`) |
| `tests/recreate.sh` | bash + curl + docker compose | `./tests/recreate.sh` |
| `tests/monitoring.sh` | bash + curl + docker compose | `./tests/monitoring.sh` (takes up to ~6 minutes) |
| `tests/load.js` | k6 | `docker compose --profile test run --rm load` |

### Updating Phase 1 tests (acceptance criterion 8)

Adding auth legitimately changes endpoint behavior. Phase 1 tests are **updated to send credentials, not skipped**:

- `test_api.py`: a fixture registers a fresh user (random email) and every Phase 1 test sends its token.
  All Phase 1 assertions stay the same.
- `recreate.sh`: registers a user first and sends the token; the storage-down part is unchanged.
- `load.js`: each virtual user registers its own account once, then runs the Phase 1 loop with its token.
  Thresholds unchanged (0 failed requests, p95 < 200 ms).

### Coverage — every acceptance criterion has at least one test

| Acceptance criterion | Test | File |
|---|---|---|
| 1 — Register, log in, log out (FR1) | Register → 201 + token; login → 200; wrong password → 401; `me` with token → 200; logout → 204; register same email → 409 | `test_api.py` |
| 2 — Unauthenticated document requests fail clearly (FR1) | Each document route with no token, a malformed token, and an expired token → 401 with `{"error": "authentication required"}` | `test_api.py` |
| 3 — Real-time rejects unauthenticated connections | Connect with no token and with an invalid token → connection refused | `test_realtime.py` |
| 4 — No access to another user's documents (FR2) | User B: list does not contain A's document; `GET` and `PUT` on it → 404; `DELETE` → 405; A's document is unchanged afterwards; B cannot `join` A's room | `test_api.py` + `test_realtime.py` |
| 5 — Peers see edits within NFR2 (FR3, NFR2) | Two sockets join the same document; 20 `PUT`s; time from sending each `PUT` to the other socket receiving `document_updated`; p95 < 500 ms | `test_realtime.py` |
| 6 — Broadcasts isolated per document | A third socket in another document receives no `document_updated` within 1 s of the `PUT`s above | `test_realtime.py` |
| 7 — Errors visible in monitoring (FR4, NFR3) | Stop postgres → send `/healthz` requests (503) for 2 minutes → the `High5xxRate` alert is firing in Prometheus (`/api/v1/alerts`) within 5 minutes of the first error → start postgres | `monitoring.sh` |
| 8 — All Phase 1 tests pass with credentials | The updated Phase 1 tests above | all |
| 9 — Combined SLA in decisions | Section 5 of `phase2-decisions.md` with the conclusion | manual |
| NFR1 — Login p95 < 200 ms | k6 scenario `login`: 10 virtual users, 1 login per second each, 60 s; threshold on login requests p95 < 200 ms | `load.js` |

## 10. Out of scope

Do **not** add any of the following, even if it seems helpful:

- Any abstraction around auth, real-time, or monitoring libraries; use them directly in `app.py`. (Phase 3)
- Extracting business rules out of the route handlers. (Phase 4)
- Use cases, DTOs, or input-validator classes. (Phase 5)
- Sharing documents between users; ownership is one user per document. (Phase 4)
- SSO, social login ("Sign in with Google"), multi-factor authentication, password reset, email verification.
- Brute-force protection or rate limiting on login.
- Server-side token revocation or refresh tokens.
- Character-level merging (OT, CRDT) or last-write-wins. Conflicts stay `409`.
- Presence indicators (who else is viewing), cursors.
- Alert notifications (email, Slack); the alert is visible in Prometheus and Grafana.
- Sentry, Datadog, central log collection, tracing.
- Deleting or renaming documents.
- Frontend frameworks or libraries, other than the pinned Socket.IO client.

## Done when

| # | Criterion | How to verify |
|---|---|---|
| 1 | Account creation, login, and logout work as specified by the chosen credential mechanism (JWT; logout is client-side) | `tests` |
| 2 | Every document endpoint rejects unauthenticated requests with a clear, distinguishable failure (`401`) | `tests` |
| 3 | The real-time channel rejects unauthenticated connections | `tests` |
| 4 | A user cannot list, read, edit, or delete another user's documents | `tests` |
| 5 | Two sessions viewing the same document see each other's edits within 500 ms (p95) | `tests` |
| 6 | Real-time broadcasts are isolated per document | `tests` |
| 7 | Application errors are visible to an operator through Grafana/Prometheus, without reading container logs | `./tests/monitoring.sh`, and the Grafana dashboard |
| 8 | All Phase 1 tests pass with credentials applied | `tests`, `./tests/recreate.sh`, `load` |
| 9 | The combined-SLA computation appears in `phase2-decisions.md` with a stated conclusion | Read section 5 |
