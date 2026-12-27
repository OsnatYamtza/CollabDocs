# ADR 0007 — Interfaces for the database and real-time, with in-memory implementations for tests

- **Status:** Accepted
- **Phase:** 3
- **Related:** [0008](0008-middleware-pipeline-and-di.md), [0005](0005-custom-jwt-auth.md)

## Context

After Phase 2, all server code was one 400-line `app.py`. Counting call sites per library:
database 14 (in 9 route handlers), real-time 7, auth 5, monitoring 6 (none inside a route handler).

Swapping the database meant editing 9 handlers (NFR3). Every test needed the full Compose stack, and
the suite took 13.1–13.6 s (NFR1, NFR2).

## Decision

- **Abstract three things: the database, real-time and auth. Not monitoring**, which was already only
  in cross-cutting code.
- **Database:** interfaces `DocumentRepository` and `UserRepository` (`typing.Protocol`, in
  `repositories.py`). Implementations: `PostgresDocumentRepository` and `PostgresUserRepository`
  (`postgres_repositories.py`), plus `MemoryDocumentRepository` and `MemoryUserRepository`
  (`memory_repositories.py`).
- **Real-time:** interface `RealtimeService` (`realtime.py`) with one operation,
  `broadcast_document`. Implementations: `SocketIORealtime` and `FakeRealtime`, which records broadcasts.
- **Auth:** a facade, `AuthService` ([0005](0005-custom-jwt-auth.md)).
- **Each library is imported in exactly one file.** `tests/unit/test_imports.py` enforces it.
- **Test fixtures:** in-memory implementations by default; `unittest.mock` only to simulate failures;
  no testcontainers. The existing full-stack suite runs on 4 workers with pytest-xdist.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Direct library calls (Phase 2) | No indirection, but a swap touches every handler and tests need infrastructure |
| Strategy pattern, chosen at runtime | Useful with several live implementations; here production always uses one, tests always the other |
| Mocks in every test | No extra classes, but each test rebuilds behavior, and the mocks drift from real behavior |
| Testcontainers | Real PostgreSQL in tests; seconds per test, and the full-stack tests already cover the adapters |

## Consequences

- **Positive:** unit tests need no infrastructure. 131 unit tests run in about 1 s.
- **Positive:** the full-stack suite fell from 13.1–13.6 s to about 6.3 s without changing a test.
- **Positive:** replacing PostgreSQL or Socket.IO touches one file.
- **Negative:** two implementations per interface to keep in step. In-memory behavior can drift from
  PostgreSQL; the 31 full-stack tests are the safety net.
- **Negative:** one more level of indirection to read through.
- **Revisit when:** in-memory and PostgreSQL behavior diverge in a way the full-stack tests miss.
