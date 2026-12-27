"""Production entry point: builds the real dependencies and the app.

gunicorn runs `app:app`. All server code is in the collabdocs/ package.
"""
import os

from collabdocs.app_factory import create_app
from collabdocs.auth_service import AuthService
from collabdocs.postgres_repositories import PostgresDocumentRepository, PostgresUserRepository
from collabdocs.socketio_realtime import SocketIORealtime

DATABASE_URL = os.environ["DATABASE_URL"]

documents = PostgresDocumentRepository(DATABASE_URL)
users = PostgresUserRepository(DATABASE_URL)
realtime = SocketIORealtime(os.environ["REDIS_URL"])
auth = AuthService(users, os.environ["JWT_SECRET"], bcrypt_rounds=9)

app = create_app(
    documents,
    users,
    realtime,
    auth,
    instance_name=os.environ.get("INSTANCE_NAME", "local"),
)
