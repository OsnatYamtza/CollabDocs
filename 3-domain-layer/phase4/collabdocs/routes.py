"""Route handlers.

They use only the abstractions passed in (no database driver, real-time,
auth, or monitoring library) and raise error types instead of building error
responses. Business rules live in the domain (collabdocs/domain/): handlers
load a Document, call its methods, and save the result.
"""
import uuid
from datetime import datetime, timezone

from flask import g, jsonify, request, send_from_directory

from . import metrics
from .domain.access_level import AccessLevel
from .domain.document import Document
from .domain.errors import PermissionDenied, VersionConflict
from .errors import AuthenticationError, ConflictError, NotFoundError, ServiceUnavailableError, ValidationError


def utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return datetime.now(timezone.utc)


def to_json(doc, user_id=None):
    """Document JSON. With user_id, adds that user's access level."""
    body = {
        "id": doc.id,
        "title": doc.title,
        "content": doc.content,
        "version": doc.version,
        "createdAt": utc(doc.created_at),
        "updatedAt": utc(doc.updated_at),
    }
    if user_id is not None:
        body["access"] = doc.level_of(user_id).value
    return body


def version_json(v, emails, with_content=False):
    body = {
        "number": v.number,
        "savedBy": {"userId": v.saved_by, "email": emails.get(v.saved_by)},
        "savedAt": utc(v.saved_at),
        "restoredFrom": v.restored_from,
    }
    if with_content:
        body["title"] = v.title
        body["content"] = v.content
    return body


def is_uuid(value):
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError):
        return False


def auth_body(user, token):
    return {"token": token, "user": {"id": str(user["id"]), "email": user["email"]}}


def load_readable(documents, doc_id, user_id):
    """The document if this user may read it. Otherwise 404, so another user's
    document looks exactly like a missing one."""
    doc = documents.get(doc_id) if is_uuid(doc_id) else None
    if doc is None or not doc.can_read(user_id):
        raise NotFoundError("document not found")
    return doc


def make_can_join(documents):
    """Anyone who may read a document may join its real-time room."""
    def can_join(user_id, doc_id):
        if not is_uuid(doc_id):
            return False
        doc = documents.get(doc_id)
        return doc is not None and doc.can_read(user_id)
    return can_join


def register_routes(app, documents, users, realtime, auth, instance_name, public_dir):

    # --- Pages ---

    @app.get("/")
    def index():
        return send_from_directory(public_dir, "index.html")

    # --- Authentication ---

    @app.post("/api/auth/register")
    def register():
        body = request.get_json(silent=True) or {}
        email = str(body.get("email", "")).strip().lower()
        password = str(body.get("password", ""))
        if "@" not in email:
            raise ValidationError("a valid email is required")
        if len(password) < 8:
            raise ValidationError("password must be at least 8 characters")
        user, token = auth.register(email, password)
        return jsonify(auth_body(user, token)), 201

    @app.post("/api/auth/login")
    def login():
        body = request.get_json(silent=True) or {}
        email = str(body.get("email", "")).strip().lower()
        password = str(body.get("password", ""))
        user, token = auth.login(email, password)
        return jsonify(auth_body(user, token))

    @app.post("/api/auth/logout")
    def logout():
        # JWTs are stateless: logging out means the browser deletes its token
        return "", 204

    @app.get("/api/auth/me")
    def me():
        user = users.get_by_id(g.user_id)
        if user is None:
            raise AuthenticationError("authentication required")
        return jsonify({"id": str(user["id"]), "email": user["email"]})

    # --- Documents (owned or shared with the user) ---

    @app.get("/api/documents")
    def list_documents():
        rows = documents.list_for_user(g.user_id)
        return jsonify([
            {"id": str(r["id"]), "title": r["title"], "updatedAt": utc(r["updated_at"]), "access": r["access"]}
            for r in rows
        ])

    @app.post("/api/documents")
    def create_document():
        body = request.get_json(silent=True) or {}
        # The title rules (required, length) are enforced by Document
        doc, first_version = Document.create(str(uuid.uuid4()), g.user_id, str(body.get("title", "")), now())
        documents.add(doc, first_version)
        doc.pull_events()  # emitted, not consumed yet (Phase 5)
        return jsonify(to_json(doc, g.user_id)), 201

    @app.get("/api/documents/<doc_id>")
    def get_document(doc_id):
        doc = load_readable(documents, doc_id, g.user_id)
        return jsonify(to_json(doc, g.user_id))

    @app.put("/api/documents/<doc_id>")
    def update_document(doc_id):
        doc = load_readable(documents, doc_id, g.user_id)

        body = request.get_json(silent=True) or {}
        if "content" not in body:
            raise ValidationError("content is required")
        version = body.get("version")
        # bool is a subclass of int in Python, so reject it explicitly
        if not isinstance(version, int) or isinstance(version, bool):
            raise ValidationError("version must be an integer")

        try:
            new_version = doc.edit(g.user_id, str(body["content"]), version, now())
            saved = documents.save_content(doc, new_version, version)
        except VersionConflict:
            saved = False
        if not saved:
            # Someone saved first (seen by the domain, or by the database at the same moment)
            current = load_readable(documents, doc_id, g.user_id)
            raise ConflictError("document was changed by someone else", current=to_json(current))

        doc.pull_events()
        # Tell every session viewing this document (on any instance)
        realtime.broadcast_document(to_json(doc))
        return jsonify(to_json(doc, g.user_id))

    # --- Sharing ---

    def collaborators_json(doc):
        owner = users.get_by_id(doc.owner_id)
        result = []
        for c in doc.collaborators:
            user = users.get_by_id(c.user_id)
            result.append({"userId": c.user_id, "email": user["email"] if user else None, "access": c.level.value})
        result.sort(key=lambda c: c["email"] or "")
        return {"owner": {"userId": doc.owner_id, "email": owner["email"] if owner else None},
                "collaborators": result}

    @app.get("/api/documents/<doc_id>/collaborators")
    def list_collaborators(doc_id):
        doc = load_readable(documents, doc_id, g.user_id)
        return jsonify(collaborators_json(doc))

    @app.put("/api/documents/<doc_id>/collaborators")
    def share_document(doc_id):
        doc = load_readable(documents, doc_id, g.user_id)
        body = request.get_json(silent=True) or {}
        email = str(body.get("email", "")).strip().lower()
        access = str(body.get("access", ""))
        # Unknown text becomes None; Document rejects it with "access must be editor or viewer"
        level = AccessLevel(access) if access in {a.value for a in AccessLevel} else None
        target = users.get_by_email(email) if email else None
        if not doc.can_share(g.user_id):
            # Checked before the email lookup, so a viewer cannot probe which emails are registered
            raise PermissionDenied()
        if target is None:
            raise NotFoundError("user not found")
        doc.share(g.user_id, str(target["id"]), level, now())
        documents.save_collaborators(doc)
        doc.pull_events()
        return jsonify(collaborators_json(doc))

    @app.delete("/api/documents/<doc_id>/collaborators/<user_id>")
    def revoke_access(doc_id, user_id):
        doc = load_readable(documents, doc_id, g.user_id)
        doc.revoke(g.user_id, user_id, now())
        documents.save_collaborators(doc)
        doc.pull_events()
        return "", 204

    # --- Version history ---

    def emails_of(user_ids):
        emails = {}
        for user_id in set(user_ids) - {None}:
            user = users.get_by_id(user_id)
            emails[user_id] = user["email"] if user else None
        return emails

    @app.get("/api/documents/<doc_id>/versions")
    def list_versions(doc_id):
        doc = load_readable(documents, doc_id, g.user_id)
        versions = documents.list_versions(doc.id)
        emails = emails_of(v.saved_by for v in versions)
        return jsonify([version_json(v, emails) for v in versions])

    def load_version(doc, number):
        old = documents.get_version(doc.id, int(number)) if number.isdigit() else None
        if old is None:
            raise NotFoundError("version not found")
        return old

    @app.get("/api/documents/<doc_id>/versions/<number>")
    def get_version(doc_id, number):
        doc = load_readable(documents, doc_id, g.user_id)
        old = load_version(doc, number)
        return jsonify(version_json(old, emails_of([old.saved_by]), with_content=True))

    @app.post("/api/documents/<doc_id>/versions/<number>/restore")
    def restore_version(doc_id, number):
        doc = load_readable(documents, doc_id, g.user_id)
        old = load_version(doc, number)
        expected = doc.version
        new_version = doc.restore(g.user_id, old, now())
        if not documents.save_content(doc, new_version, expected):
            # A save happened at the same moment
            current = load_readable(documents, doc_id, g.user_id)
            raise ConflictError("document was changed by someone else", current=to_json(current))
        doc.pull_events()
        realtime.broadcast_document(to_json(doc))
        return jsonify(to_json(doc, g.user_id))

    # --- Health and metrics ---

    @app.get("/healthz")
    def healthz():
        try:
            documents.ping()
        except ServiceUnavailableError:
            g.error = "database unreachable"
            return jsonify({"status": "unhealthy", "db": "unreachable", "instance": instance_name}), 503
        return jsonify({"status": "healthy", "db": "ok", "instance": instance_name})

    @app.get("/metrics")
    def json_metrics():
        return jsonify(metrics.json_metrics(instance_name))

    @app.get("/prometheus")
    def prometheus():
        body, content_type = metrics.prometheus_output()
        return body, 200, {"Content-Type": content_type}
