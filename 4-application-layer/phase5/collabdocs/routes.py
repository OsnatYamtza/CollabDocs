"""Route handlers: parse the request, call one use case or service, return the response.

No domain calls, no repository access, no side effects, no business logic
(Phase 5). Errors are raised by the use cases and mapped by the middleware.
"""
from flask import g, jsonify, request, send_from_directory

from .infrastructure import metrics
from .application.documents import JoinDocument
from .application.dtos import (
    CreateDocumentRequest,
    EditDocumentRequest,
    GetDocumentRequest,
    GetVersionRequest,
    JoinDocumentRequest,
    ListCollaboratorsRequest,
    ListDocumentsRequest,
    ListVersionsRequest,
    LoginRequest,
    RegisterRequest,
    RestoreVersionRequest,
    RevokeAccessRequest,
    ShareDocumentRequest,
)
from .presenters import (
    auth_json,
    collaborators_json,
    document_json,
    summary_json,
    user_json,
    version_details_json,
    version_summary_json,
)


def make_can_join(documents):
    """The real-time join check, answered by the JoinDocument use case."""
    join = JoinDocument(documents)
    return lambda user_id, doc_id: join.execute(JoinDocumentRequest(user_id, doc_id))


# Registers all the request handlers on the app
def register_routes(app, use_cases, auth, health, instance_name, public_dir):
    uc = use_cases

    # --- Pages ---

    # Serves the single-page front end
    @app.get("/")
    def index():
        return send_from_directory(public_dir, "index.html")

    # --- Authentication (infrastructure service) ---

    # Creates an account and returns a token
    @app.post("/api/auth/register")
    def register():
        req = RegisterRequest.parse(request.get_json(silent=True))
        return jsonify(auth_json(*auth.register(req.email, req.password))), 201

    # Checks the credentials and returns a token
    @app.post("/api/auth/login")
    def login():
        req = LoginRequest.parse(request.get_json(silent=True))
        return jsonify(auth_json(*auth.login(req.email, req.password)))

    # Logs the user out
    @app.post("/api/auth/logout")
    def logout():
        # JWTs are stateless: logging out means the browser deletes its token
        return "", 204

    # Returns the logged-in user
    @app.get("/api/auth/me")
    def me():
        return jsonify(user_json(auth.current_user(g.user_id)))

    # --- Documents ---

    # Lists the documents the user can see
    @app.get("/api/documents")
    def list_documents():
        return jsonify([summary_json(s) for s in uc.list_documents.execute(ListDocumentsRequest(g.user_id))])

    # Creates a new document
    @app.post("/api/documents")
    def create_document():
        req = CreateDocumentRequest.parse(g.user_id, request.get_json(silent=True))
        return jsonify(document_json(uc.create_document.execute(req))), 201

    # Returns one document
    @app.get("/api/documents/<doc_id>")
    def get_document(doc_id):
        return jsonify(document_json(uc.get_document.execute(GetDocumentRequest(g.user_id, doc_id))))

    # Saves an edit (with the expected version)
    @app.put("/api/documents/<doc_id>")
    def update_document(doc_id):
        req = EditDocumentRequest.parse(g.user_id, doc_id, request.get_json(silent=True))
        return jsonify(document_json(uc.edit_document.execute(req)))

    # --- Sharing ---

    # Lists the owner and collaborators of a document
    @app.get("/api/documents/<doc_id>/collaborators")
    def list_collaborators(doc_id):
        req = ListCollaboratorsRequest(g.user_id, doc_id)
        return jsonify(collaborators_json(uc.list_collaborators.execute(req)))

    # Gives a user access to a document
    @app.put("/api/documents/<doc_id>/collaborators")
    def share_document(doc_id):
        req = ShareDocumentRequest.parse(g.user_id, doc_id, request.get_json(silent=True))
        return jsonify(collaborators_json(uc.share_document.execute(req)))

    # Removes a collaborator's access
    @app.delete("/api/documents/<doc_id>/collaborators/<user_id>")
    def revoke_access(doc_id, user_id):
        uc.revoke_access.execute(RevokeAccessRequest(g.user_id, doc_id, user_id))
        return "", 204

    # --- Version history ---

    # Lists the saved versions of a document
    @app.get("/api/documents/<doc_id>/versions")
    def list_versions(doc_id):
        versions = uc.list_versions.execute(ListVersionsRequest(g.user_id, doc_id))
        return jsonify([version_summary_json(v) for v in versions])

    # Returns one version with its content
    @app.get("/api/documents/<doc_id>/versions/<number>")
    def get_version(doc_id, number):
        return jsonify(version_details_json(uc.get_version.execute(GetVersionRequest(g.user_id, doc_id, number))))

    # Restores an old version as the current content
    @app.post("/api/documents/<doc_id>/versions/<number>/restore")
    def restore_version(doc_id, number):
        req = RestoreVersionRequest(g.user_id, doc_id, number)
        return jsonify(document_json(uc.restore_version.execute(req)))

    # --- Health and metrics (infrastructure services) ---

    # Reports whether the app and its database are up
    @app.get("/healthz")
    def healthz():
        if not health.check():
            g.error = "database unreachable"
            return jsonify({"status": "unhealthy", "db": "unreachable", "instance": instance_name}), 503
        return jsonify({"status": "healthy", "db": "ok", "instance": instance_name})

    # Returns the JSON metrics
    @app.get("/metrics")
    def json_metrics():
        return jsonify(metrics.json_metrics(instance_name))

    # Returns the metrics in Prometheus text format
    @app.get("/prometheus")
    def prometheus():
        body, content_type = metrics.prometheus_output()
        return body, 200, {"Content-Type": content_type}
