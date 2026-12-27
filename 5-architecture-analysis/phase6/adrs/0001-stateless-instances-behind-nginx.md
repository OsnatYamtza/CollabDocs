# ADR 0001 — Two stateless app instances behind nginx, on Docker Compose

- **Status:** Accepted
- **Phase:** 1
- **Related:** [0002](0002-postgresql-optimistic-locking.md), [0006](0006-realtime-socketio-redis.md)

## Context

Phase 0 ran one Flask process on bare metal, writing JSON files to disk. It could not be reproduced on
another machine, and any crash took the product down.

The requirements gave a year-1 goal of 100,000 concurrent users. With no usage data, we took MVP as
1% of that: **1,000 concurrent users**. At one request per active user every 3 seconds, that is
about **333 requests/s** (3,333 at 10×). One gunicorn instance with 4 workers was estimated at
200–400 requests/s.

The team is one developer. Performance is the top-ranked quality attribute.

## Decision

- Containers orchestrated by **Docker Compose on a single host**.
- **Two app instances** (`app1`, `app2`), each Flask + gunicorn with 4 workers.
- **nginx** in the same Compose file as the load balancer. Socket.IO traffic goes to a separate
  upstream with `ip_hash` (sticky sessions), added in Phase 2 (`nginx.conf`).
- App instances are **stateless**: every piece of state lives in PostgreSQL or Redis.

## Alternatives Considered

| Option | Why not |
|---|---|
| Bare metal (Phase 0) | Not reproducible; the problem Phase 1 had to fix |
| One VM per instance | Needs provisioning; minutes to replace a failed instance |
| Serverless functions | Cold starts can exceed 200 ms, which hurts the top-ranked attribute; long-lived WebSocket connections fit poorly |
| Kubernetes | Runs the same containers, but its operational cost is far beyond one developer and 1,000 users |
| One instance | Simpler, but a single point of failure; 200–400 req/s is too close to 333 |

## Consequences

- **Positive:** losing one instance causes no outage. nginx retries the other (`proxy_next_upstream`),
  and Docker restarts the failed one (`restart: always`). `tests/recreate.sh` proves it.
- **Positive:** reaching 10× means adding instances: re-tuning, not re-architecture.
- **Negative:** one host and one nginx remain single points of failure. Host loss is total loss.
- **Negative:** more moving parts than Phase 0. After an app container is recreated, nginx must be
  restarted, or it keeps a stale DNS entry and returns 502.
- **Revisit when:** load approaches capacity, or host failure becomes unacceptable (see `scaling-roadmap.md`).
