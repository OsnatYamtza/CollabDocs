# CollabDocs Phase 0 — Spec

Instructions for the agent that builds Phase 0.
The decisions behind them, and why they were made, are in `phase0-decisions.md`.

Build the simplest possible version of CollabDocs: create a document with a title,
edit its content, list documents and reopen one. Data lives on disk and survives a restart.
The simplest working approach is the correct one; doing more is wrong.

## 1. Technology stack

| Topic | Use |
|---|---|
| Server language | Python 3 |
| Web framework | Flask (the only external dependency) |
| Frontend | Plain HTML, CSS and JavaScript (no framework, no build step) |
| Storage format | One JSON file per document, using Python's built-in `json` module |
| Document id | UUID4, using Python's built-in `uuid` module |
| Start command | `python app.py` → app available at `http://localhost:5000` |

One-time setup (not part of the start command):

```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## 2. API shape

REST, JSON in and out. All routes live under `/api`.

| Action | Method & route | Request body | Success response |
|---|---|---|---|
| List documents | `GET /api/documents` | — | `200` + `[{id, title, updatedAt}]`, sorted by `updatedAt`, newest first |
| Create document | `POST /api/documents` | `{"title": "..."}` | `201` + full document (content is `""`) |
| Get document | `GET /api/documents/<id>` | — | `200` + `{id, title, content, createdAt, updatedAt}` |
| Update document | `PUT /api/documents/<id>` | `{"content": "..."}` | `200` + full updated document |

Rules:

- The title is set once on create and **cannot be changed**. `PUT` updates `content` only.
- `PUT` sets `updatedAt` to the current time.
- Errors:
  - `400` — create with a missing or empty title, or update with a missing `content` field.
  - `404` — get or update a document id that does not exist.

## 3. Frontend layout

Two static pages in `public/`, served by Flask:

| Page | URL | Contents |
|---|---|---|
| List | `/` (serves `public/index.html`) | Title input + "Create" button, then the list of documents (title + last updated) |
| Editor | `/editor.html?id=<id>` | Document title (read-only), a large `<textarea>` for content, a "Save" button |

Navigation:

- Clicking a document title in the list → `editor.html?id=<id>`.
- After creating a document → go straight to its editor.
- The editor has a "← Back to documents" link to `/`.

Saving:

- Saving happens **only** when the user clicks "Save". No autosave.
- After a successful save, show a short "Saved" message.

JavaScript and CSS are written inline inside each HTML file. All UI text is in English.

## 4. Storage layout

- Folder: `data/documents/`, next to `app.py`. The server creates it if it does not exist.
- One file per document, named by its id: `data/documents/<id>.json`.
- The file name is never based on the title.

File shape:

```json
{
  "id": "3f2a9c1e-7b4d-4e8a-9f1c-2d5e6a7b8c9d",
  "title": "Meeting notes",
  "content": "Today we talked about...",
  "createdAt": "2026-11-05T10:30:00Z",
  "updatedAt": "2026-11-05T11:15:00Z"
}
```

- Timestamps are ISO 8601 in UTC, set by the server.
- Listing documents reads every file in the folder on each request. This is intentional for Phase 0.

## 5. Conventions

File layout:

```
phase0/
├── phase0-decisions.md
├── phase0-spec.md
├── app.py              # all server code, one file
├── requirements.txt    # Flask only
├── .gitignore          # ignores data/ and venv/
├── public/
│   ├── index.html
│   └── editor.html
└── data/               # created at runtime, not committed
```

Naming:

| Where | Style | Example |
|---|---|---|
| Python | snake_case (PEP 8) | `list_documents()` |
| JavaScript | camelCase | `saveDocument()` |
| JSON fields | camelCase | `updatedAt` |

Guardrails:

- No dependencies beyond Flask, on the server or in the browser (no CDN scripts, no JS libraries).
- All server code in `app.py`. No classes, no helper modules. Route handlers read and write files directly.
- Short comments, only where they help.

## 6. Out of scope

Do **not** add any of the following, even if it seems helpful:

- Database of any kind (later phase)
- Authentication or users (later phase)
- Real-time sync between tabs (later phase)
- Abstractions: no Repository pattern, no service layer, no interfaces around storage (later phase)
- Tests (later phase)
- Docker or any deployment configuration (later phase)
- Deleting a document
- Renaming a document
- Autosave
- Rich text (bold, headings, etc.) — plain text only
- Search
- Frontend frameworks or libraries
- Elaborate styling — basic CSS only

## Done when

Each item is verified manually:

1. `python app.py` starts the app and it is usable at `http://localhost:5000`.
2. Create, edit, list and reopen all work end to end.
3. Edits to a document persist across a page refresh.
4. After killing the process and starting it again, all documents and their content are still present and editable.
