# CollabDocs Phase 1 — Architecture Decisions

Phase 1 moves CollabDocs from Phase 0's local-files starter to a real platform:
state outlives the runtime, concurrent writes do not lose data, the environment is
reproducible, and an operator can see system health.

## Requirements referenced

| ID | Requirement |
|---|---|
| FR1 | Deployable to a clean machine via a documented, reproducible procedure |
| FR2 | State survives recreation of the runtime (process, container, or VM) |
| FR3 | Concurrent writes to the same document do not silently lose content |
| FR4 | An operator can determine system health without reading raw logs |
| NFR1 | Read latency: p95 < 200 ms at MVP scale |
| NFR2 | Write throughput: sustained MVP-level writes complete without queuing or request loss |
| NFR3 | Recovery time: < 60 seconds after instance loss |
| NFR4 | Scale headroom: supports 10× MVP without re-architecture (re-tuning is fine; replacing the storage tier is not) |
| NFR5 | Deployment time: < 10 minutes from a fresh git clone to a working instance |

Quality-attribute ranking: Performance > Resilience > Scalability > Consistency > Maintainability.

---

## 1. Compute model and horizontal scaling

### MVP assumption

```
Year-1 goal  = 100,000 concurrent users
MVP          = 1% × 100,000 = 1,000 concurrent users
10× MVP      = 10,000 concurrent users
```

"Concurrent" means users with a document open at the same moment, not registered users.
We have no real usage data, so we take the 1% figure from the requirements as given.
The acceptance load test (100 users) is 10% of MVP and falls inside this range.

### Load estimate

Assumption: an active user sends on average one request every 3 seconds
(open document, list, save).

```
MVP load     = 1,000 ÷ 3  ≈ 333 requests/sec
10× MVP load = 333 × 10   ≈ 3,333 requests/sec
```

Capacity of one app instance (estimate): a simple request that hits the database takes
about 10–20 ms, so one worker handles 50–100 requests/sec. With gunicorn running 4 workers:

```
One instance ≈ 4 × 50–100 = 200–400 requests/sec
```

### Decision

- **Compute shape:** containers, orchestrated by Docker Compose on a single host.
- **Instance count at MVP:** 2 app instances (Flask served by gunicorn, 4 workers each).
- **Load balancer:** nginx, running as a container in the same Compose file.

```
              ┌─────────┐
browser  ───▶ │  nginx  │ ──┬──▶ app1 (gunicorn + Flask)
              └─────────┘   └──▶ app2 (gunicorn + Flask)
                                        │
                                        ▼
                                   PostgreSQL
```

### Justification

- **Compute shape options considered:**
  - *Bare metal* is what Phase 0 does; it is the source of the "not reproducible" problem (FR1).
  - *VM* needs its own provisioning and takes minutes to replace (NFR3).
  - *Serverless* has cold starts that can exceed 200 ms, which hurts Performance, the top-ranked attribute.
  - *Kubernetes* runs containers too, but its operational cost is far beyond 1,000 users.
- **Resilience:** one instance is a single point of failure. With 2 instances (400–800 req/s
  total vs 333 needed), losing one causes no outage.
- **NFR3:** nginx stops routing to a failed instance immediately, and Docker restarts it
  (`restart: always`) within seconds.
- **NFR4:** reaching 3,333 req/s means adding instances (about 10–15). This is re-tuning,
  not re-architecture.
- **Condition:** app instances must be stateless. All state lives in the shared database
  (see Decisions 2 and 3).

### Given up

1. **Protection against host failure.** All containers run on one host, and nginx itself is
   a single instance. If the host goes down, everything goes down.
2. **Simplicity.** More moving parts than Phase 0 (nginx, two app instances, configuration),
   and debugging is harder.

---

## 2. Storage type and engine, and read-side caching

### Write estimate

Assumptions:

| Assumption | Value | Reason |
|---|---|---|
| Auto-save cadence | every 2 seconds while typing | Common in editors. The UI keeps a Save button for now, but we size for auto-save as the worst case |
| Fraction actively typing | 30% | Most of the time users read, think, or scroll |
| Peak factor | 2× average | Busy hours, e.g. start of the work day |

```
Writes/sec per active user = (1 ÷ 2) × 0.3     = 0.15

MVP average                = 1,000 × 0.15      = 150 writes/sec
MVP peak                   = 150 × 2           = 300 writes/sec
10× MVP peak               = 300 × 10          = 3,000 writes/sec
```

### Storage growth estimate

Assumptions:

| Assumption | Value |
|---|---|
| Average document size | 10 KB |
| New documents | 1 per concurrent user per day |
| Version history | none: a save overwrites content, so size depends on document count, not save count |

```
MVP (1,000 users):
  per day  = 1,000 × 10 KB      = 10 MB
  per year = 10 MB × 365        ≈ 3.65 GB

Year 1 (100,000 users):
  per day  = 100,000 × 10 KB    = 1 GB
  per year = 1 GB × 365         ≈ 365 GB
```

### Read estimate

```
MVP reads     ≈ 333 − 150    ≈ 180 reads/sec
10× MVP reads ≈ 180 × 10     ≈ 1,800 reads/sec
Primary-key read in PostgreSQL ≈ 1 ms
```

### Decision

- **Primary storage:** PostgreSQL, one table for documents.
- **Concurrency control (FR3):** optimistic locking. Each document has a `version` number.
  An update is applied only if the client's version matches the stored one, in a single
  atomic statement:
  ```sql
  UPDATE documents
  SET content = ?, version = version + 1, updated_at = now()
  WHERE id = ? AND version = ?
  ```
  If no row is updated, the API returns **409 Conflict** and the editor tells the user
  the document changed and must be reloaded.
- **Read-side caching:** none.
- **Invalidation policy:** not applicable (no cache).

Example of FR3 in action:

```
10:00  Tab A and Tab B open the document          (version = 1)
10:01  A saves with version 1  → match    → saved (version = 2)
10:02  B saves with version 1  → mismatch → 409 Conflict, nothing lost silently
```

### Justification

| Option | FR3 (atomic check-and-update) | NFR1 | NFR4 (3,000 writes/s, 365 GB) | Verdict |
|---|---|---|---|---|
| JSON files on disk | No safe locking across 2 instances | OK | Listing all files at 365 GB is very slow | Rejected — this is the Phase 0 problem |
| **PostgreSQL** | `UPDATE ... WHERE version = ?` | ~1 ms | Fits on one tuned server | **Chosen** |
| MongoDB | Conditional `update_one` | OK | OK | Viable; our data has a fixed shape, and PostgreSQL is strongly consistent by default |
| Redis with persistence | OK | Very fast | 365 GB in RAM is very expensive; a crash can lose the last seconds | Rejected |
| DynamoDB | Conditional writes | OK | OK | Rejected — cloud-only, cannot run inside Compose (FR1) |

- **FR3:** the database guarantees the version check and update are atomic.
- **NFR1:** ~1 ms primary-key reads are far below 200 ms.
- **NFR2:** 300 writes/sec at MVP peak is well within a single PostgreSQL server.
- **NFR4:** 3,000 writes/sec and 365 GB fit on one server; 10× needs re-tuning (memory, indexes),
  not a different storage tier.
- **No cache:**
  - Reads are already ~1 ms, so a cache gives no visible gain for NFR1.
  - An in-process cache with 2 instances would serve stale versions and cause false 409s (FR3).
  - A shared cache (Redis) adds a component to run and keep consistent.
  - A CDN suits static files, not content that changes every 2 seconds.
  - If reads become a problem at 10×, a PostgreSQL read replica or Redis can be added; that is re-tuning.

### Given up

1. **Automatic merging.** On conflict, the second save is rejected; the user reloads and
   re-applies their change. No Google-Docs-style merging (that comes with real-time sync).
2. **Unbounded write scaling.** PostgreSQL has a single primary for writes. It is enough
   for 3,000 writes/sec, but far beyond that would need sharding, which is re-architecture.

---

## 3. State vs compute placement

### Decision

| Question | Answer |
|---|---|
| Where state physically lives | PostgreSQL, with its data directory on a Docker **named volume** (`pgdata`) |
| Where compute runs | Stateless app containers (app1, app2) and nginx, on any host with Docker |
| What makes state outlast compute | The named volume lives outside the containers; recreating containers re-attaches the same volume |
| Recovery procedure | Automatic (see below) |

```
┌──────────────────── Docker host ────────────────────┐
│  nginx ──▶ app1 ─┐                                   │
│        └─▶ app2 ─┤   compute: can be destroyed       │
│                  ▼   and rebuilt freely              │
│              postgres                                │
│  ════════════════╪════  boundary                     │
│                  ▼                                   │
│           volume: pgdata   state: survives           │
│                            container recreation      │
└──────────────────────────────────────────────────────┘
```

### Recovery procedure (NFR3)

| What is lost | What happens | Estimated time |
|---|---|---|
| One app instance | nginx routes all traffic to the other; Docker restarts the failed one (`restart: always`) | 0 s user-visible downtime, ~5 s to recover |
| PostgreSQL container | Docker restarts it on the same volume; apps return 503 meanwhile | ~10 s |
| All containers | `docker compose up -d` | ~30 s |

All cases are under 60 seconds.

**Warning for the runbook:** `docker compose down -v` deletes the volume and all documents.
It must never be used.

### Justification

- **FR2:** state is in the volume, not inside any container. `docker compose down` followed
  by `up` creates new containers attached to the same volume, and all documents are present.
- **NFR3:** every recovery path above is automatic and under 60 seconds.
- **Alternatives:**
  - *Bind mount* works but causes permission issues across machines.
  - *Managed database (AWS RDS)* would survive host loss, but needs a cloud account, has cost,
    and cannot run in Compose (FR1).
  - *Replication* is the most resilient, but too complex for MVP.
- **Host choice:** any machine with Docker, not a specific cloud. This keeps deployment simple
  and under 10 minutes; moving to a cloud VM (e.g. EC2) later needs no structural change.

### Not covered

Loss of the host or its disk. The volume lives on the same disk (accepted in Decision 1).
Future remedy: backups or a managed database.

---

## 4. Reproducibility mechanism

### Decision

**Container images + Docker Compose + a short README.**

Prerequisites on a clean machine: **Docker** and **git** only. No Python, PostgreSQL, or nginx.

Procedure (README):

```bash
git clone <repo>
cd architecture_project
docker compose up -d --build
# open http://localhost
```

Reproducibility rules:

- **Pinned image versions:** `postgres:16`, `python:3.12-slim`, `nginx:1.27` — never `latest`.
- **Pinned Python packages** in `requirements.txt` (e.g. `flask==3.0.3`).
- **Automatic schema creation:** an `init.sql` file that PostgreSQL runs on first start.
  No manual step.

### Deployment time estimate (NFR5)

| Step | Estimate |
|---|---|
| `git clone` | ~10 s |
| Pull images (Python, PostgreSQL, nginx) | ~1 min |
| Build app image (`pip install`) | ~1 min |
| Start containers and create table | ~15 s |
| **Total** | **~3 minutes** (limit: 10) |

### Justification

- **FR1:** the whole environment is described in files (`Dockerfile`, `docker-compose.yml`,
  `init.sql`). The same files produce the same result on any machine with Docker.
- **NFR5:** about 3 minutes, well below 10.
- **Alternatives:**
  - *IaC (Terraform, CloudFormation)* provisions cloud infrastructure; we have no cloud (Decision 3).
  - *Configuration management (Ansible, Chef, Puppet)* configures existing machines, usually many;
    excessive for one host, and Docker already does this.
  - *Shell scripts + README* are fragile: they depend on the host OS and installed versions
    (Phase 0's venv failure is an example).

### What changes at 15 developers vs 1

| Topic | 1 developer | 15 developers |
|---|---|---|
| Building the image | Each developer builds locally | Built once in CI and pushed to a registry; everyone pulls the same image |
| Tests | Run manually | CI runs them automatically on every change before it reaches main |
| Configuration (passwords, ports) | Written in the Compose file | `.env.example` template; each developer has a local `.env`; secrets never go to git |
| Shared environments (staging, production) | None | Created with IaC (Terraform) so no one changes them by hand |
| Schema changes | Edit `init.sql` | A migrations tool updates existing databases without wiping them |

### Given up

1. **Docker dependency.** A machine without Docker cannot run the system.
2. **No migrations.** `init.sql` runs only when the volume is empty; future schema changes
   need a manual step or a migrations tool.

---

## 5. Observability baseline

Minimum operational visibility only. Third-party monitoring services are Phase 2.

### Decision

**Logging format:** structured JSON to stdout, one line per request.

```json
{"time": "2026-11-08T10:30:00Z", "level": "info", "instance": "app1",
 "method": "PUT", "path": "/api/documents/3f2a...", "status": 409, "duration_ms": 4}
```

- JSON makes every field filterable (e.g. all requests with status 500).
- stdout is the container convention; Docker collects it (`docker compose logs`).
- `instance` identifies which of the 2 app instances handled the request.

**Health endpoint:** `GET /healthz` checks that the process is alive **and** that PostgreSQL
is reachable, by running `SELECT 1` with a 1-second timeout.

| State | Response |
|---|---|
| All OK | `200` `{"status": "healthy", "db": "ok"}` |
| PostgreSQL unreachable | `503` `{"status": "unhealthy", "db": "unreachable"}` |

The Compose file defines a Docker healthcheck that calls `/healthz` every 10 seconds;
after 3 failures the container is marked `unhealthy`, visible in `docker compose ps`.

**Metrics:** in-process counters per instance, exposed as JSON on `GET /metrics`.

| Metric | Purpose |
|---|---|
| Request count (since start) | Request rate: is there load? |
| 5xx error count | Error rate: is something broken? |
| p50 and p95 latency (last 1,000 requests) | Direct check of NFR1 |
| 409 conflict count | How often optimistic locking stopped a save (FR3) |

The response includes `instance`. Because each instance counts only its own requests and
nginx picks one at random, the README explains how to query each instance directly.

### Justification

- **FR4:** health is visible through `/healthz` and `docker compose ps`, and key numbers through
  `/metrics`, without reading raw logs.
- **Acceptance criterion 4:** `/healthz` returns "healthy" when the system is up and detects
  when storage is unavailable. A process that cannot reach the database cannot save documents,
  so it is not healthy.
- **NFR3:** failure is detected within ~30 seconds (10 s interval × 3 retries), inside the
  60-second budget.

### Deferred to Phase 2

| Deferred | Description |
|---|---|
| Third-party monitoring | Sentry, Datadog |
| Alerting | Automatic notification (email, Slack) on failure |
| Metrics aggregation and dashboards | Prometheus + Grafana across all instances |
| Central log collection and search | e.g. ELK; for now only `docker compose logs` |
| Tracing | Following one request across all components |

### Given up

1. **Unified view.** Metrics are per instance; there is no single place showing the whole system.
2. **History.** Counters live in memory and reset when an instance restarts.

---

## Decisions Made

| # | Decision | Choice | Rationale | Trade-off | Revisit when |
|---|---|---|---|---|---|
| 1 | Compute model and horizontal scaling | Docker Compose; 2 stateless app instances (Flask + gunicorn) behind nginx; MVP = 1,000 concurrent users | ~333 req/s at MVP vs 400–800 capacity; one instance can fail with no outage (NFR3); 10× = add instances (NFR4) | Single host and single nginx are points of failure; more moving parts | Load approaches capacity, or host failure becomes unacceptable |
| 2 | Storage and caching | PostgreSQL with optimistic locking (`version`, 409 on conflict); no cache | 300 writes/s peak at MVP, 3,000 at 10×; 3.65 GB MVP, 365 GB year 1; ~1 ms reads (NFR1); atomic check-and-update (FR3) | No automatic merge on conflict; single write primary | p95 reads approach 200 ms, or writes approach single-primary limits |
| 3 | State vs compute placement | PostgreSQL data on a Docker named volume; stateless app containers; any host with Docker | Volume survives container recreation (FR2); automatic recovery in 0–30 s (NFR3) | Host or disk loss is not covered | Data loss risk from host failure becomes unacceptable |
| 4 | Reproducibility mechanism | Container images + Docker Compose + README; pinned versions; `init.sql` | Clean machine needs only Docker and git (FR1); ~3 min deploy (NFR5) | Requires Docker; no migrations | Team grows, or the schema starts changing |
| 5 | Observability baseline | JSON logs to stdout; `/healthz` with DB check; `/metrics` with 4 per-instance metrics | Health visible without logs (FR4); detection within ~30 s (NFR3) | No unified view across instances; no history | Phase 2 (external monitoring, alerting, dashboards) |
