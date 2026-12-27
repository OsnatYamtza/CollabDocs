from collabdocs.app_factory import create_app
from collabdocs.auth_service import AuthService
from collabdocs.fake_realtime import FakeRealtime
from collabdocs.memory_repositories import MemoryDocumentRepository, MemoryUserRepository
from collabdocs.routes import make_can_join
from conftest import register


def test_create_get_and_save_broadcasts_the_new_version(client, deps):
    headers = register(client)
    doc = client.post("/api/documents", json={"title": "Notes"}, headers=headers).get_json()

    assert client.get(f"/api/documents/{doc['id']}", headers=headers).get_json()["title"] == "Notes"

    saved = client.put(f"/api/documents/{doc['id']}", json={"content": "hi", "version": 1}, headers=headers)
    assert saved.status_code == 200
    assert saved.get_json()["version"] == 2
    assert deps["realtime"].broadcasts == [saved.get_json()]


def test_stale_version_returns_409_with_current_and_no_broadcast(client, deps):
    headers = register(client)
    doc = client.post("/api/documents", json={"title": "Notes"}, headers=headers).get_json()
    client.put(f"/api/documents/{doc['id']}", json={"content": "first", "version": 1}, headers=headers)

    response = client.put(f"/api/documents/{doc['id']}", json={"content": "second", "version": 1}, headers=headers)
    assert response.status_code == 409
    assert response.get_json()["current"]["content"] == "first"
    assert len(deps["realtime"].broadcasts) == 1


def test_another_users_document_is_not_found_and_not_broadcast(client, deps):
    owner = register(client, "a@example.com")
    other = register(client, "b@example.com")
    doc = client.post("/api/documents", json={"title": "Private"}, headers=owner).get_json()

    assert client.get(f"/api/documents/{doc['id']}", headers=other).status_code == 404
    response = client.put(f"/api/documents/{doc['id']}", json={"content": "x", "version": 1}, headers=other)
    assert response.status_code == 404
    assert client.get("/api/documents", headers=other).get_json() == []
    assert deps["realtime"].broadcasts == []


def test_validation_errors_keep_their_messages(client):
    headers = register(client)
    assert client.post("/api/documents", json={"title": " "}, headers=headers).get_json() == {"error": "title is required"}
    assert client.post("/api/auth/register", json={"email": "x", "password": "password123"}).status_code == 400
    doc = client.post("/api/documents", json={"title": "Notes"}, headers=headers).get_json()
    response = client.put(f"/api/documents/{doc['id']}", json={"content": "x", "version": True}, headers=headers)
    assert response.get_json() == {"error": "version must be an integer"}


def test_database_down_returns_503():
    users = MemoryUserRepository()
    auth = AuthService(users, "secret", bcrypt_rounds=4)
    app = create_app(MemoryDocumentRepository(fail=True), users, FakeRealtime(), auth)
    client = app.test_client()
    headers = register(client)

    response = client.get("/api/documents", headers=headers)
    assert response.status_code == 503
    assert response.get_json() == {"error": "database unavailable"}

    health = client.get("/healthz")
    assert health.status_code == 503
    assert health.get_json()["status"] == "unhealthy"


def test_healthz_ok(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json()["db"] == "ok"


def test_can_join_only_own_documents():
    documents = MemoryDocumentRepository()
    doc = documents.create("owner-1", "Notes")
    can_join = make_can_join(documents)
    assert can_join("owner-1", doc["id"]) is True
    assert can_join("owner-2", doc["id"]) is False
    assert can_join("owner-1", "not-a-uuid") is False
