# CollabDocs — Scaling Roadmap

How the Phase 5 architecture changes as the number of users grows. Each stage answers three questions:
**what breaks first**, **what changes**, and **roughly what it costs**.

All numbers are estimates built on the assumptions below. There is no production traffic yet.

---

## Assumptions

These are the same assumptions the earlier phases used, carried forward.

| Assumption | Value | Source |
|---|---|---|
| Peak concurrent users | 10% of monthly active users (MAU) | Year-1 goal: 100,000 concurrent out of ~1M MAU (Phase 1, Phase 2 Decision 2) |
| Requests per active user | 1 every 3 seconds | Phase 1 Decision 1 |
| Users typing at a given moment | 30% of concurrent users | Phase 2 Decision 3c |
| Saves | 1 per 2-second pause in typing → 0.5 saves/s per typing user | Phase 2 Decision 3c |
| One app instance (gunicorn, 4 workers) | 200–400 requests/s | Phase 1 Decision 1 |
| Average document content | 5 KB | New assumption for this roadmap |
| Average write rate across a day | ¼ of the peak rate | New assumption for this roadmap |
| Cost | Order of magnitude, cloud list prices, infrastructure only (no salaries) | — |

### Derived load per stage

| Stage | MAU | Peak concurrent | Requests/s | Saves/s (peak) | New version data per day |
|---|---|---|---|---|---|
| 0. MVP | 10K | 1K | ~333 | ~150 | ~16 GB |
| 1. Growth | 100K | 10K | ~3,300 | ~1,500 | ~160 GB |
| 2. Scale | 1M | 100K | ~33,000 | ~15,000 | ~1.6 TB |
| 3. Enterprise | 10M, or a B2B move | 1M | ~330,000 | ~150,000 | ~16 TB |

How the last column is computed (MVP): 150 saves/s × ¼ × 5 KB × 86,400 s ≈ 16 GB/day.

**This column is the most important finding of the roadmap.** The Phase 1 storage estimate
(3.65 GB at MVP) was made before Phase 4 added a full snapshot per save
([ADR 0010](adrs/0010-snapshot-versioning.md)). Version history, not request load, is the first
thing that breaks.

---

## Stage 0 — MVP (≈1K concurrent): today's architecture

**Architecture:** one host running Docker Compose with nginx, two app instances, PostgreSQL, Redis,
Prometheus and Grafana ([ADR 0001](adrs/0001-stateless-instances-behind-nginx.md)).

### What breaks first

| # | Break point | When | Evidence |
|---|---|---|---|
| 1 | **Version storage** grows ~16 GB/day, ~6 TB/year, on one local disk | Within weeks | Derived load table above |
| 2 | **Host loss is total loss.** No backups; the database is one Docker volume | Any day | ADR 0001 and Phase 1 Decision 3 |
| 3 | **Schema changes are manual SQL scripts** | Next schema change | `phase2-migrate.sql`, `phase4-migrate.sql` |

Request load is not a problem: about 333 requests/s against 400–800 for two instances.
The load test passed with no failures (edit p95 about 105 ms).

### What changes (no re-architecture)

- **Version retention policy:** keep every version for 24 hours, then one per hour for 30 days, then
  one per day. This cuts stored versions by roughly 90%. Restored versions and the latest version are always kept.
- **Nightly `pg_dump` to object storage**, plus a tested restore procedure.
- **A migrations tool** (for example Alembic) instead of hand-run SQL files.

### Rough cost

| Item | Monthly |
|---|---|
| One VM (4 vCPU, 16 GB RAM) | ~$100–150 |
| Disk (1 TB) and backups | ~$50–100 |
| **Total** | **~$150–250** |

---

## Stage 1 — Growth (≈10K concurrent)

### What breaks first

| # | Break point | Why |
|---|---|---|
| 1 | **App capacity on one host.** ~3,300 requests/s needs about 10–15 instances | One VM cannot hold them |
| 2 | **Single host and single nginx** | One failure takes everything down; more users notice |
| 3 | **Version storage** ~160 GB/day before pruning | The retention policy from Stage 0 becomes required |
| 4 | **Logs are per container** | No search across 15 instances when something fails |

### What changes

- **Leave a single host.** Run the same containers on a managed container platform (for example ECS)
  or a small Kubernetes cluster, across two availability zones.
- **A managed load balancer** replaces nginx, with sticky sessions for Socket.IO (today's `ip_hash`).
- **Managed PostgreSQL** with a standby replica and automatic failover.
- **Managed Redis** for Socket.IO pub/sub.
- **Central logs** (for example Loki or CloudWatch) and Prometheus scraping instances it discovers itself.
- **CI/CD** that builds images and deploys without downtime.

No code changes: the app is already stateless, and the repository and real-time interfaces
([ADR 0007](adrs/0007-ports-and-in-memory-adapters.md)) do not change.

### Rough cost

| Item | Monthly |
|---|---|
| 10–15 app containers | ~$600–1,200 |
| Managed PostgreSQL with standby | ~$500–1,000 |
| Managed Redis, load balancer, logs, storage | ~$400–800 |
| **Total** | **~$1.5–3K** |

---

## Stage 2 — Scale (≈100K concurrent): the year-1 goal

### What breaks first

| # | Break point | Why |
|---|---|---|
| 1 | **The single PostgreSQL write primary.** ~15,000 saves/s, each a two-row transaction (document plus version) | Past what one primary handles comfortably ([ADR 0002](adrs/0002-postgresql-optimistic-locking.md)) |
| 2 | **The `versions` table** reaches tens of TB even after pruning | Indexes, vacuum and backups slow down |
| 3 | **100K WebSocket connections on the API instances** | Long-lived connections and short HTTP requests compete for the same workers |
| 4 | **Lost side effects.** At this volume, process crashes between commit and broadcast happen daily | [ADR 0012](adrs/0012-in-process-event-dispatcher.md): the dispatcher is in-process |
| 5 | **Conflicts.** Shared team documents make simultaneous editing common, so the 409 conflict bar becomes a daily annoyance | [ADR 0006](adrs/0006-realtime-socketio-redis.md) revisit condition |

### What changes

- **Separate the real-time tier.** Socket.IO servers become their own deployment, scaled by connection
  count. This is the first service extraction (see Analysis 4 in `phase6-analysis.md`).
- **Read replicas** for lists, version history and `GetDocument`. Writes stay on the primary.
- **Move old versions out of PostgreSQL** to object storage. The `versions` table keeps metadata and
  recent content; it is partitioned by month.
- **Transactional outbox plus a message queue** replaces the in-process dispatcher for broadcast and
  audit. The use case writes events to an outbox table in the same transaction as the save.
- **Larger write primary**, and connection pooling with PgBouncer.
- **Start evaluating OT or CRDT** for live co-editing, if conflict metrics show it.

### Rough cost

| Item | Monthly |
|---|---|
| App and real-time containers (~100–150) | ~$6–12K |
| PostgreSQL primary, standby and 2–3 read replicas | ~$5–10K |
| Object storage for versions (tens of TB) | ~$1–3K |
| Redis cluster, message queue, logs, tracing | ~$3–6K |
| **Total** | **~$15–30K** |

---

## Stage 3 — Enterprise (≈1M concurrent, or a move to B2B)

Either ten times the year-1 goal, or a business decision to sell to companies
([ADR 0004](adrs/0004-b2c-market-and-sla.md)).

### What breaks first

| # | Break point | Why |
|---|---|---|
| 1 | **One write primary, even the largest** | ~150,000 saves/s |
| 2 | **One region** | B2B needs ~99.9%; one region cannot promise it |
| 3 | **Custom authentication** | Companies require SSO and admin control ([ADR 0005](adrs/0005-custom-jwt-auth.md)) |
| 4 | **Three access levels** | Companies need admin roles, groups and audit exports ([ADR 0009](adrs/0009-document-aggregate-and-permissions.md)) |
| 5 | **One codebase for 30–40 developers** | Deploys and code ownership become the bottleneck |

### What changes

- **Shard PostgreSQL by `document_id`**, for example with Citus or routing in the repository. Every query
  is already by document, which makes sharding natural.
- **Multi-region deployment**, with each document homed in one region.
- **An external identity provider with SSO**, behind a new `Authenticate` interface (the one missing today).
- **Split into services along team lines**, as proposed in Analysis 4 of `phase6-analysis.md`.
- **Collaborative editing with a CRDT** if live co-editing is the product's core.
- An on-call rotation and contractual SLAs.

### Rough cost

| Item | Monthly |
|---|---|
| Compute across regions | ~$60–120K |
| Sharded databases with replicas | ~$40–100K |
| Storage, queues, observability, identity provider | ~$30–80K |
| **Total** | **~$150–300K** |

---

## Summary

| Stage | Concurrent | First break | Key change | Monthly cost |
|---|---|---|---|---|
| 0. MVP | 1K | Version storage, no backups | Retention policy, backups, migrations tool | ~$150–250 |
| 1. Growth | 10K | One host | Managed platform, managed DB with failover | ~$1.5–3K |
| 2. Scale | 100K | One write primary, WebSocket load | Separate real-time tier, read replicas, outbox and queue | ~$15–30K |
| 3. Enterprise | 1M or B2B | One region, custom auth | Sharding, multi-region, SSO, services by team | ~$150–300K |

**What stays the same at every stage:** the domain (`collabdocs/domain/`), the use cases
(`collabdocs/application/`), and the repository and real-time interfaces. Phases 3–5 put every
infrastructure choice behind an interface, so most of this roadmap is new adapters and new
deployment, not rewritten business logic.
