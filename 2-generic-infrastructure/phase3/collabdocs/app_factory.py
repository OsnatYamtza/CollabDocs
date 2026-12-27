"""Builds the Flask app from its dependencies (explicit dependency injection).

Production passes the PostgreSQL repositories and Socket.IO; unit tests pass
the in-memory repositories and the fake real-time service.
"""
import os

from flask import Flask

from .middleware import register_middleware
from .routes import make_can_join, register_routes

DEFAULT_PUBLIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public")


def create_app(documents, users, realtime, auth, instance_name="local", public_dir=DEFAULT_PUBLIC_DIR):
    app = Flask(__name__, static_folder=public_dir, static_url_path="")
    register_middleware(app, auth, instance_name)
    register_routes(app, documents, users, realtime, auth, instance_name, public_dir)
    realtime.attach(app, auth.verify_token, make_can_join(documents))
    return app
