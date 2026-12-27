# CollabDocs Phase 5 — Architecture Decisions

Phase 5 adds an application layer between the route handlers and the domain. Use cases take over
the orchestration (load, call the domain, save, trigger side effects, build the response). Route
handlers shrink to parse, call one use case, return. The domain events from Phase 4 are finally consumed.

## Requirements referenced

| ID | Requirement |
|---|---|
| FR1 | Every business operation goes through a use case with a plain input and a plain output; operations that do not touch the domain go through infrastructure services |
| FR2 | Route handlers are thin: parse the request, call one use case or service, return the response; no domain calls, no repository access, no manual side effects |
| FR3 | The API never exposes domain objects; request and response DTOs define what crosses the boundary |
| FR4 | Errors map from type to HTTP status and a uniform envelope, in one place |
| FR5 | Domain events from Phase 4 are consumed; side effects happen because of the event |
| NFR1 | Framework-independent use cases: use case files import nothing from the web framework |
| NFR2 | Domain–API isolation: renaming or adding a domain field does not automatically change the API response |
| NFR3 | Unit-testable use cases: tested with in-memory repositories and an in-memory real-time service; no HTTP, database, or real-time server |

Quality-attribute ranking: Performance > Resilience > Scalability > Consistency > Maintainability.

### The two problems after Phase 4

1. **Orchestration mixed with HTTP handling:** every route handler repeats load → domain → save →
   side effects → response. The logic cannot be reused or tested without HTTP, and the real-time
   broadcast is called by hand, so a forgotten call leaves users without an update.
2. **Domain internals can leak:** the API shape is built ad hoc next to the domain objects, so the
   contract follows whatever the domain looks like.

---

## 1. Use case boundaries

### Audit of the Phase 4 route handlers

| Route handler | Domain methods it calls |
|---|---|
| `list_documents` | none (repository summary query) |
| `create_document` | `Document.create`, `pull_events` |
| `get_document` | `can_read` |
| `update_document` | `can_read`, `edit`, `pull_events`; manual broadcast |
| `list_collaborators` | `can_read`, `collaborators` |
| `share_document` | `can_read`, `can_share`, `share`, `pull_events` |
| `revoke_access` | `can_read`, `revoke`, `pull_events` |
| `list_versions` | `can_read` |
| `get_version` | `can_read` |
| `restore_version` | `can_read`, `restore`, `pull_events`; manual broadcast |
| real-time `join` check | `can_read` |
| `register`, `login`, `logout`, `me` | none (AuthService) |
| `healthz`, `json_metrics`, `prometheus` | none |
| `index` | none (static file) |

### Rule

A use case is one action a user performs on a document. It loads the document or relies on one of
its rules.

### Classification test

If the operation needs the `Document` or its permission rules, it is a use case. Otherwise it is
an infrastructure service.

### Granularity

One use case per user action. Looking up user emails or listing versions are repository calls
inside a use case, not use cases of their own.

### Use cases

| Use case | What it does | Returns |
|---|---|---|
| `ListDocuments` | The user's documents and documents shared with them | list of `DocumentSummary` |
| `CreateDocument` | Creates a document through `Document.create` | `DocumentDetails` |
| `GetDocument` | Checks read access | `DocumentDetails` |
| `EditDocument` | Checks read access, edits, saves | `DocumentDetails` |
| `ListCollaborators` | Checks read access | `CollaboratorList` |
| `ShareDocument` | Checks share access, finds the user by email, shares, saves | `CollaboratorList` |
| `RevokeAccess` | Removes a collaborator, saves | nothing |
| `ListVersions` | Checks read access | list of `VersionSummary` |
| `GetVersion` | Checks read access | `VersionDetails` |
| `RestoreVersion` | Checks read access, restores, saves | `DocumentDetails` |
| `JoinDocument` | Found by the audit: the real-time join uses the read rule | yes / no |

### Infrastructure services

- **AuthService** (exists since Phase 3): register, login, logout, current user.
- **Health and metrics:** check the database and the server, not a document.
- **Index page:** a static file.

### Justification

Every business operation goes through a use case (FR1). Every route handler calls exactly one use
case or service (FR2). Use cases take plain inputs and import no Flask (NFR1).

---

## 2. DTO design

### Request DTOs

One per use case: a frozen dataclass with the user id and the values from the request. Example:

```
EditDocumentRequest(user_id, document_id, content, base_version)
```

They live in the application layer next to the use cases. They never hold a Flask object.

### Response DTOs

Purpose-specific, one shape per view:

| DTO | Contains | Omits |
|---|---|---|
| `DocumentSummary` | id, title, updated at, access | content |
| `DocumentDetails` | id, title, content, version, owner, created/updated at, access | collaborators, events |
| `CollaboratorList` | owner and collaborators, each with user id, email, access | — |
| `VersionSummary` | number, saved by (id, email), saved at, restored from | content |
| `VersionDetails` | everything in the summary plus content | — |

### Mappers

Free functions in the application layer turn a domain object into a response DTO. They are the
only code that knows both sides. The domain knows nothing about DTOs.

### DTO to JSON

The route handlers turn a response DTO into JSON with the same field names as today (camelCase).
The browser and the prior tests do not change.

### Single shape vs many shapes

| Option | Pro | Con |
|---|---|---|
| One shape per entity | Simpler, fewer classes | The list carries content it does not need |
| **Purpose-specific shapes** (chosen) | The list stays small; each view has exactly what it needs | More classes |

Performance is ranked first, so the list must not carry document content.

### Justification

No domain object crosses the API (FR3). Renaming a domain field changes only its mapper, not the
response (NFR2).

---

## 3. Error mapping

### Categories

| Code | Status | Meaning | Raised by |
|---|---|---|---|
| `invalid_input` | 400 | **New category:** a field is missing or has the wrong type (e.g. version is not a number, access is not editor/viewer) | Application layer, when building the request DTO, before the document is touched |
| `rule_violation` | 400 | A business rule is broken (empty title, sharing with the owner) | Domain |
| `unauthenticated` | 401 | No token or an invalid token | Middleware (token check), AuthService |
| `permission_denied` | 403 | The user can read the document but not do this action | Domain |
| `not_found` | 404 | The document does not exist or the user cannot read it (existence is not revealed); also unknown version, collaborator, or user | Use case (document, user), domain (version, collaborator) |
| `conflict` | 409 | Someone else saved first; the current document is in `details.current` | Domain |
| `unavailable` | 503 | The database is unreachable | Repository adapter |
| `internal` | 500 | Any unexpected error; no internal details exposed | Middleware (fallback) |

### Envelope

```
{"error": "message", "code": "invalid_input", "requestId": "...", "details": {...}}
```

- `error` stays a string, as today, so the browser keeps working.
- `code` is a fixed value from the table above.
- `requestId` is the request ID from the Phase 3 middleware.
- `details` appears only when there is more to say: field-level reasons for `invalid_input`,
  the current document for `conflict`.

**Behavior changes (legitimate: the envelope rule changed):**

- Every error body gains `code` and `requestId`. About seventeen prior assertions compare the whole
  error body; they are updated to check `error` and `code` instead, and each change is recorded in `PROGRESS.md`.
- On a conflict, the current document moves from the top-level `current` field into `details.current`.
  Two places in the browser and the conflict tests are updated.

### Where the mapping lives

In one table inside the Phase 3 error-handling middleware, which is expanded. Use cases only raise
typed errors; they know nothing about HTTP status codes.

### Justification

Every error type maps to one status and one envelope, in one place (FR4).

---

## 4. Side-effect coordination

### Events and their side effects

| Event | Side effect |
|---|---|
| `DocumentCreated` | audit log line |
| `DocumentEdited` | real-time broadcast `document_updated`; audit log line |
| `DocumentShared` | audit log line |
| `AccessRevoked` | audit log line |
| `VersionRestored` | real-time broadcast `document_updated`; audit log line |

The audit log line records who did what and when. It costs almost nothing and gives a trail.

### Mechanism

| Option | Pro | Con |
|---|---|---|
| Direct calls in the use case | Explicit and simple | Every new use case must remember to call the side effect — the problem Phase 5 fixes |
| **In-process synchronous event dispatcher** (chosen) | Use cases do not know the side effects; handlers are added in one place | One more component |
| External message queue | Durable, cross-process | A new service and extra latency; no need today |

The use case saves, pulls the events, and passes them to the dispatcher. The dispatcher calls every
handler subscribed to that event type.

### Rules

- **Order:** events are dispatched only after a successful save. A failed save dispatches nothing.
- **Handler failure:** logged, never fails the request, because the save already happened. Same as
  a failed broadcast today.
- **Registration:** all handlers are subscribed in one place, the `create_app` composition root.
- **Handler input:** the event plus the document state after the save. The broadcast needs the
  content, and this avoids an extra database read (performance is ranked first).

### Switch condition

Move to an external message queue when a side effect must survive a server crash (e.g. email
notifications), when a side effect is slow enough to hurt request latency, or when a handler must
run in a different process or service.

### Justification

The broadcast happens because of the event, not because a handler remembered it (FR5). In tests the
dispatcher is replaced by an in-memory one that only collects events (NFR3).

---

## Decisions Made

| # | Decision | Choice | Rationale | Trade-off | Revisit when |
|---|---|---|---|---|---|
| 1 | Use case boundaries | Eleven use cases, one per user action on a document (including `JoinDocument`); auth, health, metrics, index stay infrastructure services | Rule from the audit: needs the Document or its rules → use case (FR1, FR2) | More files than handlers | A new action needs more than one aggregate |
| 2 | DTO design | Frozen request DTO per use case; purpose-specific response DTOs; free-function mappers in the application layer; JSON field names unchanged | No domain object crosses the API (FR3); a domain rename touches only the mapper (NFR2); lists stay small (performance) | More classes to maintain | The API gets versioned or a second client needs different shapes |
| 3 | Error mapping | Eight codes, one table in the error middleware; envelope `{error, code, requestId, details}`; new `invalid_input` raised when building request DTOs | One place, one envelope (FR4); `error` stays a string so clients keep working | Prior tests that compare whole error bodies are updated; conflict body moves `current` into `details` | Clients need localized messages or field paths |
| 4 | Side-effect coordination | In-process synchronous dispatcher after a successful save; handlers for broadcast and audit log; failures logged, not fatal | Side effects driven by events (FR5); use cases testable with an in-memory dispatcher (NFR3) | Side effects are lost if the process dies right after the save | A side effect must be durable, is slow, or runs in another service |
