# ADR 0009 — `Document` as the aggregate root, with a three-level permission model

- **Status:** Accepted
- **Phase:** 4
- **Related:** [0010](0010-snapshot-versioning.md), [0011](0011-use-cases-dtos-error-envelope.md), [0004](0004-b2c-market-and-sla.md)

## Context

After Phase 3, business rules sat in route handlers: "title required", the conflict check, the
ownership check. Phase 4 added sharing and versions, which would multiply those rules (FR1, FR2).
Every permission question needed one answer, in one place (FR4).

## Decision

- **A pure domain package, `collabdocs/domain/`,** with no Flask, database or library imports
  (enforced by `tests/unit/test_imports.py`).
- **Ubiquitous language:** Document, Owner, Collaborator, Access Level, Version, Restore, Share.
- **`Document` is the aggregate root** (`domain/document.py`). Inside: title, content, version number,
  owner id, collaborators. **Outside, referenced by id:** `Version` (immutable) and the user.
- **Value objects:** `Collaborator`, `AccessLevel`.
- **Every rule is a method:** `edit`, `share`, `revoke`, `restore`, and the only permission questions,
  `can_read`, `can_edit`, `can_share`, `can_restore`. A broken rule raises a domain error
  (`domain/errors.py`).
- **Domain events** (`domain/events.py`) are collected inside `Document` and read with `pull_events()`.
- **Three levels:** Owner (everything), Editor (read, edit, restore), Viewer (read). Only the owner shares.
  Sharing again replaces the level. Ownership never transfers.

## Alternatives Considered

| Option | Tradeoff |
|---|---|
| Rules in route handlers or services (anemic model) | Fewer classes, but rules repeat and drift |
| Versions inside the aggregate | Simpler consistency, but every edit loads the whole history; performance is ranked first |
| Collaborators as their own aggregate | Smaller `Document`, but the permission check and the edit would be in different consistency boundaries |
| More levels (commenter, admin) | Richer sharing; no comment feature exists, and admin is a B2B need |
| A generic ACL or role system | Flexible, but far more than B2C sharing needs |

## Consequences

- **Positive:** every rule lives in one class and is tested without a database (`tests/unit/domain/`).
- **Positive:** the conflict check is part of `Document.edit`, so it cannot be skipped.
- **Negative:** `Document` holds many rules in one class.
- **Negative:** an edit and its new `Version` must be saved in one transaction, which the repository handles.
- **Negative:** no delegated sharing, no admin, no expiry.
- **Revisit when:** `Document` grows too large to read, or the market moves to B2B or B2G.
