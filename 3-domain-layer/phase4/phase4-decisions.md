# CollabDocs Phase 4 — Architecture Decisions

Phase 4 adds a domain layer: a small set of classes that hold the business rules of CollabDocs
and know nothing about HTTP, the database, or the real-time library. On top of it, Phase 4 ships
document sharing and version history.

## Requirements referenced

| ID | Requirement |
|---|---|
| FR1 | Business rules live in pure domain objects, not in route handlers |
| FR2 | Document sharing: multiple users can be granted access; access levels and grant rules are enforced by the domain |
| FR3 | Version history: every meaningful edit creates a version; earlier versions can be listed and restored; restoring never destroys history |
| FR4 | Permission checks go through one set of domain methods; there is exactly one way to answer "can this user do X to this document?" |
| FR5 | The domain emits events for created, edited, shared, and restored; events are not consumed yet (Phase 5) |
| NFR1 | Pure domain: domain objects import nothing from infrastructure or framework libraries |
| NFR2 | Plain-value tests: domain rules are tested by constructing objects from plain values; no database, HTTP, real-time server, or fixtures |
| NFR3 | Speed: the full domain test suite runs in milliseconds |

Quality-attribute ranking: Performance > Resilience > Scalability > Consistency > Maintainability.

### The three problems after Phase 3

1. **Business rules are invisible:** checks such as "title is required" or "the document belongs to
   this user" are one-off lines inside route handlers. There is no single place that says what the system means.
2. **Sharing is missing:** only the owner can open a document, so two different users cannot collaborate.
3. **No version history:** every save overwrites the previous content; there is no recovery and no audit trail.

---

## 1. Ubiquitous language

Each term is defined the way a product person would say it. Where the technical word differs
from the business word, the business word wins.

| Term | Definition |
|---|---|
| **Document** | A piece of writing, with a title and content, that a user created. |
| **Owner** | The user who created the document; they can do everything with it. |
| **Collaborator** | A user the owner has added to the document. |
| **Access Level** | What a collaborator is allowed to do with the document, such as read it or edit it. |
| **Version** | A snapshot of the document at a moment in time: what it said, who saved it, and when. |
| **Restore** | Bringing the document back to an earlier version; this is saved as a new version and nothing is lost. |
| **Share** | Giving another user access to a document at a given access level. |

Chosen business terms over technical ones: **Access Level** (not "permission" or "ACL"),
**Restore** (not "rollback"), **Version** (not "revision row").

---

## 2. Entities vs Value Objects

### Classification

| Term | Kind | Why |
|---|---|---|
| Document | **Entity** | Has a lasting identity (its id) and content that changes over time |
| Version | **Entity**, immutable | Has an identity (document id + version number) because users ask to restore "version N"; never changes after it is created |
| Collaborator | **Value Object** | A pair of user id and access level; changing the level replaces the pair |
| Access Level | **Value Object** | A closed set of levels |
| Owner | **Value Object** | The creating user's id, held inside the document |

**Share** and **Restore** are actions, so they are methods on `Document`, not classes.

### Behavior on entities

Each method enforces one invariant. A broken rule raises a domain error.

| Method | Invariant it enforces |
|---|---|
| `Document(...)` | The title is non-empty and shorter than 200 characters |
| `edit(user_id, content, base_version)` | Only a user allowed to edit can change content; content is required; a save based on an outdated version is rejected as a conflict |
| `share(by, target, level)` / `revoke(by, target)` | Only a user allowed to share can add or remove collaborators; the owner cannot be added as a collaborator |
| `restore(by, version)` | Only a user allowed to restore can restore; restoring creates a new version |
| `can_read` / `can_edit` / `can_share` / `can_restore` | The only way in the system to ask what a user may do (FR4) |

`Version` has no behavior: it is created by `Document` and never changes.

The rules "title is required", "content is required", and the conflict check move from the route
handlers into `Document`. The 200-character title limit is new.

### Justification (FR1)

Every business rule lives in one place, inside `Document`. Route handlers only call these methods
and translate the result into HTTP.

---

## 3. Aggregate boundaries

**Aggregate root:** `Document`. Every change goes through it.

**Inside the aggregate** (changed only through `Document`):

- title and content
- current version number
- owner id
- collaborators and their access levels

Collaborators must be inside: to decide whether a user may edit, the document must see the list
at that moment, in the same consistency boundary as the edit itself.

**Outside the aggregate** (referenced by id):

| Aggregate | Referenced by | Why outside |
|---|---|---|
| **Version** | document id | Performance is ranked first: keeping versions inside would load the whole history on every edit. A version never changes after it is created, so there is nothing to keep consistent with it. On an edit, `Document` produces the new `Version`, and both are saved in the same database transaction. |
| **User** | user id | A user exists independently of any document; the document holds only the id. |

**Sanity check:** the only thing that must change together with an edit is the current version
number, and it is inside the aggregate. The version record is append-only, so it can live outside.

**Two users editing at the same time:** both go through `Document`. The version-number check
rejects whoever saves second with a conflict, as today.

---

## 4. Permission model

### Levels

| Level | Why it exists |
|---|---|
| **Owner** | The user who created the document; can do everything |
| **Editor** | Read, edit, and restore; the level collaboration needs |
| **Viewer** | Read only; share a document without risk to its content |

Three levels, no more: there is no comment feature, so no comment-only level, and no admin level (see market below).

### Capabilities per level

| Operation | Owner | Editor | Viewer |
|---|---|---|---|
| Read content and version history | ✓ | ✓ | ✓ |
| Edit content | ✓ | ✓ | — |
| Restore a version | ✓ | ✓ | — |
| Share and revoke | ✓ | — | — |

Restore is allowed to editors because it destroys nothing; it is no riskier than an edit.

### Grant rules

- Only the owner shares, and can grant only **Editor** or **Viewer**.
- Nobody can grant **Owner**: ownership does not transfer.
- An editor cannot share, not even at their own level.

### Special-case rules

- Adding the owner as a collaborator fails with a domain error.
- Sharing again with an existing collaborator **replaces** their level, without an error. This is how a level is raised or lowered.
- A document can be shared only with a user who already exists.

### Tie to the market

Phase 2 chose the B2C market, where simple sharing with friends is enough. So there is no admin
level (needed by B2B) and no automatic access expiry (needed by B2G). Moving to another market
adds a level without changing the existing ones.

---

## 5. Versioning and conflict semantics

### What is a version

Every save creates a version. Autosave fires only after two seconds without typing, so in practice
a version is "a pause in writing", not a keystroke. Every save already increments the version
number, so the version number and the history entry number are the same number.

Rejected: one version per time window. It would require changing an existing version, or keeping
two different numbers.

### What restore means

- **Who:** the owner and editors (Decision 4).
- **What happens:** a new version is created with the content of the earlier version. It records
  who restored it and which version it was restored from. No version is deleted.
- **Undoing a restore:** restore the version from before the restore; that is also recorded as a new version.

### Domain-level conflict resolution

The domain keeps the Phase 2 strategy: a save based on a version that is no longer current is
rejected as a conflict. The browser receives the current content and decides what to do.
No locking, no automatic merge.

A restore is not checked against a base version: it is a deliberate action that is always built
on top of the current version.

### Justification (FR3)

History is complete and never deleted.

---

## Decisions Made

| # | Decision | Choice | Rationale | Trade-off | Revisit when |
|---|---|---|---|---|---|
| 1 | Ubiquitous language | Document, Owner, Collaborator, Access Level, Version, Restore, Share | Business terms over technical ones; one vocabulary for code and product (FR1) | Code names differ from some database column names | A product person uses a different word for the same thing |
| 2 | Entities vs value objects | Entities: Document, Version (immutable); value objects: Collaborator, Access Level, Owner; Share and Restore are methods | Every invariant enforced by a method on Document (FR1); plain-value construction (NFR1, NFR2) | Document carries many rules in one class | Document grows large enough to need splitting |
| 3 | Aggregate boundaries | Root: Document (content, version number, owner, collaborators); Version and User outside, referenced by id | Performance first: an edit does not load history; permission checks see collaborators in the same boundary as the edit | Edit and new version must be saved in one transaction by the repository | Versions need to change after creation |
| 4 | Permission model | Three levels: Owner (all), Editor (read, edit, restore), Viewer (read); only the owner shares; re-share replaces the level | Fewest levels that support collaboration in B2C (FR2); one set of can_* methods (FR4) | No delegation of sharing, no admin, no expiry | Moving to B2B (admin) or B2G (access lifecycle) |
| 5 | Versioning and conflicts | A version per save; restore by owner or editor creates a new version recording who and from which version; conflicting saves rejected (409) | History never destroyed (FR3); same strategy as Phase 2, no new mechanism | Many versions per document; storage grows with every pause in writing | Storage cost of versions becomes significant |
