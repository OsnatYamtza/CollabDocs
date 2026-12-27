# CollabDocs

A minimal collaborative document editor: create documents, edit them, list and reopen them.
Runs as two app instances behind nginx, with PostgreSQL for storage, all in Docker Compose.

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

Then open **http://localhost**.

The first run downloads images and builds the app, which takes a few minutes.
The database table is created automatically.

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

Each instance counts only its own requests, which is why metrics are read from each instance directly.
`curl http://localhost/metrics` also works, but returns the numbers of whichever instance nginx picked.

## 6. Run the tests

The stack must be running (`docker compose up -d`) first.

| Tests | Command |
|---|---|
| API tests (FR1, FR3, FR4) | `docker compose --profile test run --rm tests` |
| Recreate and storage-down tests (FR2, FR4) | `./tests/recreate.sh` (needs bash and curl) |
| Load test: 100 users, 1 write/sec each, 60 s | `docker compose --profile test run --rm load` |

The tests create documents named "Test doc", "Recreate test" and "Load test N"; they stay in the list afterwards.
