# ADR 0010 — Version history as a full snapshot per save

- **Status:** Accepted
- **Phase:** 4
- **Related:** [0006](0006-realtime-socketio-redis.md), [0009](0009-document-aggregate-and-permissions.md)

## Context

Phase 4 required complete version history that is never destroyed, plus restore (FR3).

Saves are already debounced to one per 2-second pause in typing ([0006](0006-realtime-socketio-redis.md)),
and every save already increments the document's `version` number.

## Decision

- **Every save creates a `Version` row with the full content** (`versions` table, `Version` in
  `domain/version.py`). The version number and the history entry number are the same number.
- **Restore** (owner or editor) creates a **new** version with the old content, recording who restored
  and from which version (`restored_from`). Nothing is deleted.
- The edit and its version are written in **one transaction** (`save_content` in `postgres_repositories.py`).
- A restore is not checked against a base version: it is a deliberate action on top of the current version.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| One version per time window (e.g. per minute) | Fewer rows, but needs editing an existing version or keeping two numbers |
| Diffs between versions | Much less storage, but reading version N means applying N diffs |
| Event Sourcing (store every change, rebuild state) | A complete trail and any point in time, but replay cost and much more complexity (see `phase6-analysis.md`, Analysis 3) |
| Restore by deleting later versions | Simpler list, but destroys history, against FR3 |

## Consequences

- **Positive:** reading or restoring any version is one primary-key read.
- **Positive:** simple to reason about and test: a version never changes.
- **Negative:** storage grows with every pause in typing. A 10 KB document saved 100 times is 1 MB of history.
- **Negative:** history shows what each version contained, not who typed which character.
- **Revisit when:** version storage becomes a significant cost (then diffs, or pruning older versions).
