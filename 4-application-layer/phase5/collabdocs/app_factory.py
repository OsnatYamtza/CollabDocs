"""Builds the Flask app from its dependencies (explicit dependency injection).

The composition root: production passes the PostgreSQL repositories and
Socket.IO; unit tests pass the in-memory repositories and the fake real-time
service. Here, and only here, use cases get their dependencies and event
handlers are subscribed to the dispatcher.
"""
import os
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from flask import Flask

from .application.dispatcher import EventDispatcher
from .application.documents import CreateDocument, EditDocument, GetDocument, JoinDocument, ListDocuments
from .application.event_handlers import subscribe_all
from .application.sharing import ListCollaborators, RevokeAccess, ShareDocument
from .application.versions import GetVersion, ListVersions, RestoreVersion
from .health_service import HealthService
from .middleware import register_middleware
from .presenters import document_json
from .routes import make_can_join, register_routes

# Folder with the static front-end files
DEFAULT_PUBLIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public")


# The clock and the id generator are passed into use cases instead of being called inside them,
# so tests can pass a fixed time or id
def clock():
    return datetime.now(timezone.utc)


# Returns a new random UUID string
def new_id():
    return str(uuid.uuid4())


# Each use case gets only the dependencies it needs; read-only use cases get no dispatcher
def build_use_cases(documents, users, dispatcher):
    return SimpleNamespace(
        list_documents=ListDocuments(documents),
        create_document=CreateDocument(documents, dispatcher, clock, new_id),
        get_document=GetDocument(documents),
        edit_document=EditDocument(documents, dispatcher, clock),
        join_document=JoinDocument(documents),
        list_collaborators=ListCollaborators(documents, users),
        share_document=ShareDocument(documents, users, dispatcher, clock),
        revoke_access=RevokeAccess(documents, dispatcher, clock),
        list_versions=ListVersions(documents, users),
        get_version=GetVersion(documents, users),
        restore_version=RestoreVersion(documents, dispatcher, clock),
    )


# Builds the whole app from the given adapters; used by production and tests
def create_app(documents, users, realtime, auth, instance_name="local", public_dir=DEFAULT_PUBLIC_DIR):
    # 1. Side effects: handlers are subscribed once, here, before any use case can publish
    dispatcher = EventDispatcher()
    subscribe_all(dispatcher, realtime, document_json)
    use_cases = build_use_cases(documents, users, dispatcher)

    # 2. The web layer: middleware first, so it wraps every route registered after it
    app = Flask(__name__, static_folder=public_dir, static_url_path="")
    register_middleware(app, auth, instance_name)
    register_routes(app, use_cases, auth, HealthService(documents), instance_name, public_dir)
    # 3. Real-time: the same token check and the same read rule (JoinDocument) as the REST API
    realtime.attach(app, auth.verify_token, make_can_join(documents))
    return app
