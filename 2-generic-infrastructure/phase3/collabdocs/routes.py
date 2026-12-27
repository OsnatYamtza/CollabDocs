"""Route handlers.

They use only the abstractions passed in (no database driver, real-time,
auth, or monitoring library) and raise error types instead of building error
responses. Business rules such as "only the owner sees a document" still live
here (Phase 4 moves them).
"""
import uuid
from datetime import timezone

from flask import g, jsonify, request, send_from_directory

from . import metrics
from .errors import AuthenticationError, ConflictError, NotFoundError, ServiceUnavailableError, ValidationError


def utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_json(row):
    return {
        "id": str(row["id"]),
        "title": row["title"],
        "content": row["content"],
        "version": row["version"],
        "createdAt": utc(row["created_at"]),
        "updatedAt": utc(row["updated_at"]),
    }


def is_uuid(value):
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError):
        return False


def auth_body(user, token):
    return {"token": token, "user": {"id": str(user["id"]), "email": user["email"]}}


def make_can_join(documents):
    """Ownership rule for joining a document's real-time room."""
    def can_join(user_id, doc_id):
        return is_uuid(doc_id) and documents.get(doc_id, user_id) is not None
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

    # --- Documents (each user sees only their own) ---

    @app.get("/api/documents")
    def list_documents():
        rows = documents.list_by_owner(g.user_id)
        return jsonify([
            {"id": str(r["id"]), "title": r["title"], "updatedAt": utc(r["updated_at"])}
            for r in rows
        ])

    @app.post("/api/documents")
    def create_document():
        body = request.get_json(silent=True) or {}
        title = str(body.get("title", "")).strip()
        if not title:
            raise ValidationError("title is required")
        row = documents.create(g.user_id, title)
        return jsonify(to_json(row)), 201

    @app.get("/api/documents/<doc_id>")
    def get_document(doc_id):
        row = documents.get(doc_id, g.user_id) if is_uuid(doc_id) else None
        # Another user's document looks exactly like a missing one
        if row is None:
            raise NotFoundError("document not found")
        return jsonify(to_json(row))

    @app.put("/api/documents/<doc_id>")
    def update_document(doc_id):
        if not is_uuid(doc_id):
            raise NotFoundError("document not found")

        body = request.get_json(silent=True) or {}
        if "content" not in body:
            raise ValidationError("content is required")
        version = body.get("version")
        # bool is a subclass of int in Python, so reject it explicitly
        if not isinstance(version, int) or isinstance(version, bool):
            raise ValidationError("version must be an integer")

        row = documents.update_content(doc_id, g.user_id, str(body["content"]), version)
        if row is not None:
            doc = to_json(row)
            # Tell every session viewing this document (on any instance)
            realtime.broadcast_document(doc)
            return jsonify(doc)

        current = documents.get(doc_id, g.user_id)
        if current is None:
            raise NotFoundError("document not found")
        raise ConflictError("document was changed by someone else", current=to_json(current))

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
