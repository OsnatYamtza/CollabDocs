# ADR 0012 — An in-process, synchronous event dispatcher for side effects

- **Status:** Accepted
- **Phase:** 5
- **Related:** [0011](0011-use-cases-dtos-error-envelope.md), [0006](0006-realtime-socketio-redis.md), [0009](0009-document-aggregate-and-permissions.md)

## Context

In Phase 4, two route handlers (update and restore) called the real-time broadcast by hand. Any new
use case that changed a document had to remember to do the same (FR5).

Phase 4 already produced domain events (`DocumentCreated`, `DocumentEdited`, `DocumentShared`,
`AccessRevoked`, `VersionRestored`) through `Document.pull_events()`. Phase 5 also wanted an audit
trail of who did what.

## Decision

- **`EventDispatcher`** (`application/dispatcher.py`) with `subscribe(event_type, handler)` and
  `publish(events, document)`.
- A use case **saves first, then pulls the events and publishes them.** A failed save publishes nothing.
- **Handlers** (`application/event_handlers.py`):
  `broadcast_handler` on `DocumentEdited` and `VersionRestored`, and `audit_handler` on all five events,
  which writes one JSON audit line.
- **A failing handler is logged and never fails the request**: the save already happened.
- All subscriptions are made in one place, `create_app`.
- Handlers get the event plus the document after the save, so the broadcast needs no extra database read.
- Tests use `RecordingDispatcher`, which only collects events.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Direct calls in each use case | Explicit, but every new use case must remember every side effect |
| External message queue (RabbitMQ, Kafka, Redis Streams) | Durable and cross-process, but a new service and extra latency, with no side effect that needs it today |
| Transactional outbox table | Guarantees an event is never lost after a commit; needs a poller and a new table |
| Asynchronous in-process (thread pool) | Faster response, but harder to test, and still lost on a crash |

## Consequences

- **Positive:** use cases do not know their side effects. A new side effect is one handler and one subscription.
- **Positive:** every change leaves an audit line in the logs.
- **Negative:** side effects are not durable. If the process dies between the commit and the
  broadcast, viewers miss that update until they reload.
- **Negative:** handlers run on the request thread, so a slow handler slows the response.
- **Revisit when:** a side effect must survive a crash (e.g. email), is slow, or must run in another
  service. Then: an outbox plus a queue.
