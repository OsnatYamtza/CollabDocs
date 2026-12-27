# ADR 0011 — One use case per user action, with DTOs and a uniform error envelope

- **Status:** Accepted
- **Phase:** 5
- **Related:** [0009](0009-document-aggregate-and-permissions.md), [0008](0008-middleware-pipeline-and-di.md), [0012](0012-in-process-event-dispatcher.md)

## Context

After Phase 4, route handlers loaded documents, called domain methods, saved, broadcast and built
JSON. Each did orchestration by hand, and domain objects leaked into responses.

Error bodies had no stable code a client could test, and no link to the request log line.

## Decision

- **Eleven use cases,** one per user action on a document, each a class with `execute(req)`:
  `ListDocuments`, `CreateDocument`, `GetDocument`, `EditDocument`, `JoinDocument` (`application/documents.py`),
  `ListCollaborators`, `ShareDocument`, `RevokeAccess` (`application/sharing.py`),
  `ListVersions`, `GetVersion`, `RestoreVersion` (`application/versions.py`).
  Rule: if it needs `Document` or its rules, it is a use case. Auth, health and metrics stay infrastructure services.
- **Frozen request DTOs** with a `parse()` classmethod that raises `ValidationError` for bad input
  (`application/dtos.py`).
- **Purpose-specific response DTOs:** `DocumentSummary` has no content; `DocumentDetails` does.
- **Mappers** (`application/mappers.py`) turn domain objects into DTOs. **Presenters**
  (`presenters.py`) turn DTOs into camelCase JSON, with field names unchanged.
- **Route handlers** (`routes.py`) are two or three lines: parse, execute, present.
- **One error table** in `middleware.py`, eight codes, one envelope:
  `{"error", "code", "requestId", "details"}`. A conflict carries the current document in `details.current`.
- The application layer imports no Flask (enforced by `test_imports.py`).

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Keep orchestration in route handlers | Fewer files, but logic is tied to Flask and hard to test |
| One service class per aggregate (`DocumentService`) | Fewer classes, but grows into one large class with many dependencies |
| One response shape per entity | Fewer classes, but the document list would carry every document's content |
| Return domain objects and serialize them | No DTOs, but a domain rename changes the API |
| Error codes decided in each handler | Flexible, but drifts; the envelope would differ per handler |

## Consequences

- **Positive:** every business operation is tested without Flask: 33 use-case tests in about 0.1 s.
- **Positive:** a domain rename touches only a mapper. Clients test a fixed `code`, and `requestId`
  links a response to its log line.
- **Negative:** more classes: about thirteen request DTOs, seven response DTOs, eleven use cases.
- **Negative:** this was a visible API change. About seventeen whole-body test assertions were updated,
  and the editor now reads `details.current`.
- **Revisit when:** the API is versioned, or a second client needs different shapes.
