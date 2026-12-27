# CollabDocs Phase 0 — Decisions

Phase 0 is the simplest possible version of CollabDocs: create a document with a title,
edit its content, list documents and reopen one. Data lives on disk and survives a restart.
No architecture yet. The simplest working approach is the correct one; doing more is wrong.

The instructions for the agent that builds it are in `phase0-spec.md`.

## Decisions Made

| # | Topic | Decision | Why |
|---|---|---|---|
| 1 | Server language | Python 3 + Flask | Preferred language; Flask is the smallest way to serve a few routes and static pages |
| 2 | Frontend | Plain HTML, CSS and JavaScript, no framework | No build step and no dependencies |
| 3 | Storage | One JSON file per document, no database | The simplest storage that survives a restart |
| 4 | Document id | UUID4 | Unique without any counter or database; file names never depend on the title |
| 5 | API | 4 REST routes: list, create, get, update | Exactly the four actions the phase requires |
| 6 | Title | Set once on create, cannot be changed | Renaming is not required in this phase |
| 7 | Saving | Only when the user clicks "Save", no autosave | Simple and predictable |
| 8 | List order | Sorted by last update, newest first | The document worked on most recently is at the top |
| 9 | UI language | English | |
| 10 | Code layout | All server code in one `app.py`, no classes or helper modules | The smallest amount of code that works |

## Out of scope

Deferred to later phases: database, authentication, real-time sync, abstractions
(repository, service layer), tests, Docker and deployment.

Not planned: deleting, renaming, autosave, rich text, search, frontend frameworks,
elaborate styling.
