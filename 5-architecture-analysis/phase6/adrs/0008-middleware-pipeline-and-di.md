# ADR 0008 — One middleware pipeline for cross-cutting concerns, and manual dependency injection

- **Status:** Accepted
- **Phase:** 3; error table expanded in 5
- **Related:** [0007](0007-ports-and-in-memory-adapters.md), [0011](0011-use-cases-dtos-error-envelope.md)

## Context

In Phase 2, token checks, error responses, logging and timing were repeated inside route handlers.
Adding one more concern meant touching every handler (FR2).

Tests needed a way to give the app in-memory dependencies ([0007](0007-ports-and-in-memory-adapters.md))
without infrastructure (NFR1).

## Decision

- **One pipeline in `middleware.py`, in this order:**
  1. request ID and start timer
  2. token check (protected paths only)
  3. the route handler
  4. error mapping: a typed error becomes a status code and a JSON body
  5. response headers (`X-Request-ID`, `X-Response-Time`), metrics, one JSON log line
- **Typed errors** (`errors.py`) raised by handlers, mapped in one place. Phase 5 turned this into one
  table, `ERROR_TABLE`, with eight codes ([0011](0011-use-cases-dtos-error-envelope.md)).
- **Dependency injection by hand:**
  `create_app(documents, users, realtime, auth, ...)` in `app_factory.py` is the composition root.
  Production passes PostgreSQL, Socket.IO and the real `AuthService`. Tests pass in-memory versions.
  Since Phase 5 it also builds the use cases and subscribes the event handlers.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Decorators on each handler | Explicit per handler, but easy to forget one |
| Returning error responses instead of raising | More explicit flow, but every layer must pass errors up by hand |
| A DI framework (e.g. dependency-injector) | Automatic wiring, but a new library and its concepts for a handful of objects |
| A custom DI container | Extra code to register and look up objects |
| Global module-level objects | Simplest, but tests cannot swap them cleanly |

## Consequences

- **Positive:** a concern is written once. Handlers contain no logging, timing or error formatting.
- **Positive:** all wiring is visible in one function, and a test swaps everything in one call.
- **Negative:** errors travel as exceptions, which is less visible than returned values.
- **Negative:** wiring is manual, and `create_app` grows with every new dependency.
- **Deferred:** rate limiting and CORS (one origin behind nginx).
- **Revisit when:** manual wiring becomes error-prone, or rate limiting is needed.
