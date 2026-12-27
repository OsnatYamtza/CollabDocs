# ADR 0006 — Real-time with Socket.IO and Redis pub/sub; debounced saves; no OT or CRDT

- **Status:** Accepted
- **Phase:** 2
- **Related:** [0002](0002-postgresql-optimistic-locking.md), [0012](0012-in-process-event-dispatcher.md)

## Context

Phase 2 required that a saved edit appear for other viewers without a refresh, within 500 ms (NFR2).
Two instances ([0001](0001-stateless-instances-behind-nginx.md)) mean a viewer may be connected to a
different instance from the one that saved.

Assuming 30% of users type at about 5 keystrokes per second, saving every keystroke would be
1,500 writes/s at MVP: ten times what PostgreSQL was sized for.

Consistency was ranked fourth among the quality attributes.

## Decision

- **Socket.IO** with one room per document. **Redis pub/sub** carries broadcasts between instances
  (`SocketIORealtime` in `socketio_realtime.py`).
- **Debounced save:** the editor saves after **2 seconds without typing**, about 150 writes/s at MVP.
- **Conflicts: keep optimistic locking** ([0002](0002-postgresql-optimistic-locking.md)). No
  character-level merge.
- **The JWT is sent in the Socket.IO handshake.** Joining a room requires read access to the document
  (`JoinDocument` use case since Phase 5).
- nginx routes Socket.IO with `ip_hash`, so a client stays on one instance.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Pusher or Ably | Managed and scalable, about $49+/month, an external SLA factor and vendor lock-in |
| Raw WebSocket | Free, but about 40 hours to build reconnects and edge cases ourselves |
| Last write wins | Simplest, but silently loses content and breaks the Phase 1 409 test |
| Operational Transform | Character-level merge, as in Google Docs; very complex for a fourth-ranked attribute |
| CRDT | Character-level merge that also works offline; very complex, and the document format changes |
| Save on every keystroke | Instant persistence, but 10× the writes and many more 409s |

## Consequences

- **Positive:** broadcasts arrive in milliseconds, inside our own network, at $0.
- **Positive:** writes match the database sizing, and conflicts are rare because each user sees the
  others' saves.
- **Negative:** two people typing in the same document at the same time still conflict. One of them
  merges by hand.
- **Negative:** Redis is one more component. If it fails, saving still works, but viewers on the other
  instance stop getting updates.
- **Negative:** up to 2 seconds of typing can be lost if the tab closes.
- **Revisit when:** users often edit the same document at the same time (then OT or CRDT).
