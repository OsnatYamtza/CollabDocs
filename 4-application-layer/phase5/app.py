"""Production entry point: builds the real dependencies and the app.

gunicorn runs `app:app`. All server code is in the collabdocs/ package.
"""
# Imports: the app factory and the production adapters
import os

from collabdocs.app_factory import create_app
from collabdocs.infrastructure.auth_service import AuthService
from collabdocs.infrastructure.postgres_repositories import PostgresDocumentRepository, PostgresUserRepository
from collabdocs.infrastructure.socketio_realtime import SocketIORealtime

# Settings come from environment variables set in docker-compose.yml; a missing one
# stops the app at startup instead of failing later on the first request
DATABASE_URL = os.environ["DATABASE_URL"]

# The real adapters. Unit tests build the same app with in-memory ones instead
# (tests/unit/conftest.py), which is why they are created here and passed in
documents = PostgresDocumentRepository(DATABASE_URL)
users = PostgresUserRepository(DATABASE_URL)
realtime = SocketIORealtime(os.environ["REDIS_URL"])
auth = AuthService(users, os.environ["JWT_SECRET"], bcrypt_rounds=9)

# Build the Flask app from the real dependencies
app = create_app(
    documents,
    users,
    realtime,
    auth,
    instance_name=os.environ.get("INSTANCE_NAME", "local"),
)
