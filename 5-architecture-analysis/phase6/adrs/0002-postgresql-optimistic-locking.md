# ADR 0002 — PostgreSQL with optimistic locking, no cache

- **Status:** Accepted
- **Phase:** 1 (storage); 2 (kept for real-time conflicts)
- **Related:** [0006](0006-realtime-socketio-redis.md), [0010](0010-snapshot-versioning.md)

## Context

Two app instances ([0001](0001-stateless-instances-behind-nginx.md)) write to the same documents, so
storage must make "check the version, then update" atomic (FR3). JSON files on disk could not.

Estimates from Phase 1: about 300 writes/s at MVP peak (3,000 at 10×), 3.65 GB at MVP and 365 GB in
year 1. Reads by primary key take about 1 ms, against a 200 ms target.

The data has a fixed shape: documents, users, collaborators, versions.

## Decision

- **PostgreSQL** is the only primary store.
- **Optimistic locking:** each document has a `version`. A save runs
  `UPDATE documents ... WHERE id = %s AND version = %s`. If no row changes, the API returns
  **409 Conflict** (`PostgresDocumentRepository.save_content` in `postgres_repositories.py`).
- **No read cache.**
- A connection pool (`psycopg_pool.ConnectionPool`) is shared by both repositories in a process.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| JSON files (Phase 0) | No safe locking across two instances; listing is slow at 365 GB |
| MongoDB | Has conditional `update_one` and would work; rejected because the data has a fixed shape and PostgreSQL is strongly consistent by default |
| Redis with persistence | Very fast, but 365 GB in RAM is expensive, and a crash can lose the last seconds |
| DynamoDB | Has conditional writes, but is cloud-only and cannot run inside Compose (FR1) |
| Pessimistic locking (lock while editing) | No 409s, but a lock held by a closed tab blocks everyone; needs timeouts and a lock store |
| In-process cache | Two instances would serve stale versions and cause false 409s |
| Shared Redis cache | Possible later; reads are already ~1 ms, so no visible gain today |

## Consequences

- **Positive:** a stale save is never applied silently. Two simultaneous saves give one 200 and one 409,
  and that test has passed since Phase 1.
- **Positive:** one database, strong consistency, simple operations.
- **Negative:** no automatic merge. The second writer gets the conflict bar in `public/editor.html` and
  merges by hand.
- **Negative:** one write primary. Fine for 3,000 writes/s; far beyond needs sharding.
- **Negative:** `init.sql` runs only on an empty volume. Schema changes since then are manual scripts
  (`phase2-migrate.sql`, `phase4-migrate.sql`), not a migrations tool.
- **Revisit when:** p95 reads approach 200 ms, writes approach the single-primary limit, or concurrent
  editing of one document becomes common.
