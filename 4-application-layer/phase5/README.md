# CollabDocs

A minimal collaborative document editor: register, log in, create documents, edit them,
and see edits from your other open sessions live, without refreshing.
Runs as two app instances behind nginx, with PostgreSQL for storage, Redis for real-time
broadcasts, and Prometheus + Grafana for monitoring, all in Docker Compose.

## 1. Prerequisites

- Docker, with the Compose plugin (`docker compose version` must work)
- git

Nothing else: no Python, PostgreSQL or nginx on the host.

## 2. Install and run

```bash
git clone <repo>
cd architecture_project
docker compose up -d --build
```

Then open **http://localhost**, click **Register**, and create documents.
Each user sees their own documents and the ones shared with them. In a document you own,
use **Share** to give another registered user editor or viewer access; **History** lists every
saved version and can restore one.

The first run downloads images and builds the app, which takes a few minutes.
The database table is created automatically.

### Upgrading an existing Phase 1 install

The database table is created only on the very first start. On an install that already ran
Phase 1, run this once after `docker compose up -d --build`:

```bash
docker compose exec -T postgres psql -U collabdocs -d collabdocs < phase2-migrate.sql
```

Phase 1 documents stay in the database but belong to no user, so nobody sees them.

### Upgrading an existing Phase 2 or Phase 3 install

Sharing and version history need two new tables. Run this once after `docker compose up -d --build`:

```bash
docker compose exec -T postgres psql -U collabdocs -d collabdocs < phase4-migrate.sql
```

Every existing document starts its version history with its current content.

## 3. Stop

```bash
docker compose down
```

Documents are kept. Run `docker compose up -d` to start again.

## 4. Warning

**Never run `docker compose down -v`.** The `-v` flag deletes the `pgdata` volume, and with it all documents.

## 5. Check health

| What | Command |
|---|---|
| Status of every container (look for `healthy`) | `docker compose ps` |
| Health of the system (`200` healthy, `503` storage unavailable) | `curl http://localhost/healthz` |
| Logs (one JSON line per request) | `docker compose logs -f app1 app2` |
| Metrics of `app1` | `docker compose exec app1 python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/metrics').read().decode())"` |
| Metrics of `app2` | Same command with `app2` |

| Monitoring dashboard (errors, latency, load, firing alerts) | **http://localhost:3000** (Grafana, dashboard "CollabDocs") |
| Alerts (5xx rate ≥ 1% for 1 minute) | **http://localhost:9090/alerts** (Prometheus) |

Each instance counts only its own requests, which is why metrics are read from each instance directly.
`curl http://localhost/metrics` also works, but returns the numbers of whichever instance nginx picked.

## 6. Run the tests

The unit tests need nothing running; all other tests need the stack running (`docker compose up -d`) first.

| Tests | Command |
|---|---|
| Unit tests (in-memory, no stack, no network) | `docker compose --profile test run --rm unit` |
| Domain tests only (business rules, plain values) | `docker compose --profile test run --rm unit pytest -q tests/unit/domain` |
| Use case tests only (application layer, in-memory, no Flask) | `docker compose --profile test run --rm unit pytest -q tests/unit/application` |
| API, auth, real-time and sharing tests (run in parallel, 4 workers) | `docker compose --profile test run --rm tests` |
| Recreate and storage-down tests | `./tests/recreate.sh` (needs bash and curl) |
| Monitoring test: a 5xx spike fires the alert within 5 minutes | `./tests/monitoring.sh` (needs bash and curl; takes a few minutes) |
| Load test: 100 users writing + 10 users logging in, 60 s | `docker compose --profile test run --rm load` |

The tests register their own users (`...@example.com`), so their documents do not appear in your account.

## 7. Error responses

Every error has the same JSON shape:

```json
{"error": "version must be an integer", "code": "invalid_input", "requestId": "…", "details": {"fields": {"version": "version must be an integer"}}}
```

`code` is one of `invalid_input`, `rule_violation`, `unauthenticated`, `permission_denied`, `not_found`,
`conflict`, `unavailable`, `internal`. `details` appears only when there is more to say: the bad fields,
or on a `409` conflict the current document in `details.current`.

Every business action also writes one audit line to the app log (`"type": "audit"`), for example
`docker compose logs app1 | grep audit`.
