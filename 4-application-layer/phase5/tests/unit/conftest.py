"""Unit test fixtures: the app built with in-memory dependencies. No database, Redis, or network."""
import pytest

from collabdocs.app_factory import create_app
from collabdocs.infrastructure.auth_service import AuthService
from collabdocs.infrastructure.fake_realtime import FakeRealtime
from collabdocs.infrastructure.memory_repositories import MemoryDocumentRepository, MemoryUserRepository

SECRET = "unit-test-secret"


@pytest.fixture
def deps():
    users = MemoryUserRepository()
    return {
        "documents": MemoryDocumentRepository(),
        "users": users,
        "realtime": FakeRealtime(),
        # Low bcrypt cost keeps unit tests fast; production uses 9
        "auth": AuthService(users, SECRET, bcrypt_rounds=4),
    }


@pytest.fixture
def app(deps):
    return create_app(deps["documents"], deps["users"], deps["realtime"], deps["auth"], instance_name="unit")


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, email="a@example.com", password="password123"):
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.get_json()['token']}"}
