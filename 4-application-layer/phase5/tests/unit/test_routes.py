import uuid
from datetime import datetime, timezone

from collabdocs.app_factory import create_app
from collabdocs.domain.access_level import AccessLevel
from collabdocs.domain.document import Document
from collabdocs.infrastructure.auth_service import AuthService
from collabdocs.infrastructure.fake_realtime import FakeRealtime
from collabdocs.infrastructure.memory_repositories import MemoryDocumentRepository, MemoryUserRepository
from collabdocs.routes import make_can_join
from conftest import register


def error_of(response):
    """(message, code) of an error response (Phase 5 envelope)."""
    body = response.get_json()
    return body["error"], body["code"]

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def test_create_get_and_save_broadcasts_the_new_version(client, deps):
    headers = register(client)
    doc = client.post("/api/documents", json={"title": "Notes"}, headers=headers).get_json()

    assert client.get(f"/api/documents/{doc['id']}", headers=headers).get_json()["title"] == "Notes"

    saved = client.put(f"/api/documents/{doc['id']}", json={"content": "hi", "version": 1}, headers=headers)
    assert saved.status_code == 200
    assert saved.get_json()["version"] == 2
    # The broadcast goes to every viewer, so it carries no access level
    broadcast = dict(saved.get_json())
    assert broadcast.pop("access") == "owner"
    assert deps["realtime"].broadcasts == [broadcast]


def test_stale_version_returns_409_with_current_and_no_broadcast(client, deps):
    headers = register(client)
    doc = client.post("/api/documents", json={"title": "Notes"}, headers=headers).get_json()
    client.put(f"/api/documents/{doc['id']}", json={"content": "first", "version": 1}, headers=headers)

    response = client.put(f"/api/documents/{doc['id']}", json={"content": "second", "version": 1}, headers=headers)
    assert response.status_code == 409
    assert response.get_json()["details"]["current"]["content"] == "first"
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
    assert error_of(client.post("/api/documents", json={"title": " "}, headers=headers)) == ("title is required", "rule_violation")
    assert client.post("/api/auth/register", json={"email": "x", "password": "password123"}).status_code == 400
    doc = client.post("/api/documents", json={"title": "Notes"}, headers=headers).get_json()
    response = client.put(f"/api/documents/{doc['id']}", json={"content": "x", "version": True}, headers=headers)
    assert error_of(response) == ("version must be an integer", "invalid_input")


def test_database_down_returns_503():
    users = MemoryUserRepository()
    auth = AuthService(users, "secret", bcrypt_rounds=4)
    app = create_app(MemoryDocumentRepository(fail=True), users, FakeRealtime(), auth)
    client = app.test_client()
    headers = register(client)

    response = client.get("/api/documents", headers=headers)
    assert response.status_code == 503
    assert error_of(response) == ("database unavailable", "unavailable")

    health = client.get("/healthz")
    assert health.status_code == 503
    assert health.get_json()["status"] == "unhealthy"


def test_healthz_ok(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json()["db"] == "ok"


def test_can_join_only_readable_documents():
    documents = MemoryDocumentRepository()
    doc, first = Document.create(str(uuid.uuid4()), "owner-1", "Notes", NOW)
    doc.share("owner-1", "viewer-1", AccessLevel.VIEWER, NOW)
    documents.add(doc, first)
    documents.save_collaborators(doc)
    can_join = make_can_join(documents)
    assert can_join("owner-1", doc.id) is True
    assert can_join("viewer-1", doc.id) is True
    assert can_join("owner-2", doc.id) is False
    assert can_join("owner-1", "not-a-uuid") is False
    assert can_join("owner-1", str(uuid.uuid4())) is False


# --- Phase 4: sharing and version history ---

def make_doc(client, owner, title="Shared"):
    return client.post("/api/documents", json={"title": title}, headers=owner).get_json()


def share(client, owner, doc, email, access):
    return client.put(f"/api/documents/{doc['id']}/collaborators", json={"email": email, "access": access},
                      headers=owner)


def test_title_of_200_characters_returns_400(client):
    headers = register(client)
    response = client.post("/api/documents", json={"title": "x" * 200}, headers=headers)
    assert response.status_code == 400
    assert error_of(response) == ("title must be shorter than 200 characters", "rule_violation")


def test_owner_shares_and_editor_lists_reads_and_edits(client, deps):
    owner = register(client, "a@example.com")
    editor = register(client, "b@example.com")
    doc = make_doc(client, owner)

    response = share(client, owner, doc, "B@example.com", "editor")
    assert response.status_code == 200
    body = response.get_json()
    assert body["owner"]["email"] == "a@example.com"
    assert [(c["email"], c["access"]) for c in body["collaborators"]] == [("b@example.com", "editor")]

    assert client.get("/api/documents", headers=editor).get_json()[0]["access"] == "editor"
    assert client.get(f"/api/documents/{doc['id']}", headers=editor).get_json()["access"] == "editor"
    saved = client.put(f"/api/documents/{doc['id']}", json={"content": "by b", "version": 1}, headers=editor)
    assert saved.status_code == 200
    assert client.get(f"/api/documents/{doc['id']}", headers=owner).get_json()["content"] == "by b"
    assert deps["realtime"].broadcasts[-1]["content"] == "by b"


def test_viewer_reads_but_cannot_edit_share_or_restore(client):
    owner = register(client, "a@example.com")
    viewer = register(client, "b@example.com")
    register(client, "c@example.com")
    doc = make_doc(client, owner)
    share(client, owner, doc, "b@example.com", "viewer")

    assert client.get(f"/api/documents/{doc['id']}", headers=viewer).status_code == 200
    response = client.put(f"/api/documents/{doc['id']}", json={"content": "x", "version": 1}, headers=viewer)
    assert response.status_code == 403
    assert error_of(response) == ("you do not have permission to do this", "permission_denied")
    assert share(client, viewer, doc, "c@example.com", "viewer").status_code == 403
    # Not "user not found": a viewer cannot probe which emails exist
    assert share(client, viewer, doc, "nobody@example.com", "viewer").status_code == 403
    assert client.post(f"/api/documents/{doc['id']}/versions/1/restore", headers=viewer).status_code == 403


def test_share_errors(client):
    owner = register(client, "a@example.com")
    register(client, "b@example.com")
    doc = make_doc(client, owner)
    assert error_of(share(client, owner, doc, "nobody@example.com", "editor")) == ("user not found", "not_found")
    assert error_of(share(client, owner, doc, "a@example.com", "editor")) == ("the owner cannot be a collaborator", "rule_violation")
    assert error_of(share(client, owner, doc, "b@example.com", "owner")) == ("access must be editor or viewer", "rule_violation")
    assert share(client, owner, doc, "b@example.com", "admin").status_code == 400


def test_stranger_gets_404_on_every_new_route(client):
    owner = register(client, "a@example.com")
    stranger = register(client, "b@example.com")
    doc = make_doc(client, owner)
    base = f"/api/documents/{doc['id']}"
    assert client.get(base + "/collaborators", headers=stranger).status_code == 404
    assert share(client, stranger, doc, "a@example.com", "viewer").status_code == 404
    assert client.delete(base + "/collaborators/x", headers=stranger).status_code == 404
    assert client.get(base + "/versions", headers=stranger).status_code == 404
    assert client.get(base + "/versions/1", headers=stranger).status_code == 404
    assert client.post(base + "/versions/1/restore", headers=stranger).status_code == 404


def test_revoke(client):
    owner = register(client, "a@example.com")
    other = register(client, "b@example.com")
    doc = make_doc(client, owner)
    user_id = share(client, owner, doc, "b@example.com", "editor").get_json()["collaborators"][0]["userId"]

    assert client.delete(f"/api/documents/{doc['id']}/collaborators/{user_id}", headers=owner).status_code == 204
    assert client.get(f"/api/documents/{doc['id']}", headers=other).status_code == 404
    response = client.delete(f"/api/documents/{doc['id']}/collaborators/{user_id}", headers=owner)
    assert error_of(response) == ("collaborator not found", "not_found")


def test_versions_list_get_and_restore(client, deps):
    owner = register(client, "a@example.com")
    doc = make_doc(client, owner)
    base = f"/api/documents/{doc['id']}"
    client.put(base, json={"content": "one", "version": 1}, headers=owner)
    client.put(base, json={"content": "two", "version": 2}, headers=owner)

    versions = client.get(base + "/versions", headers=owner).get_json()
    assert [v["number"] for v in versions] == [3, 2, 1]
    assert versions[0]["savedBy"]["email"] == "a@example.com"
    assert "content" not in versions[0]

    assert client.get(base + "/versions/2", headers=owner).get_json()["content"] == "one"
    assert error_of(client.get(base + "/versions/9", headers=owner)) == ("version not found", "not_found")
    assert client.get(base + "/versions/abc", headers=owner).status_code == 404

    restored = client.post(base + "/versions/2/restore", headers=owner)
    assert restored.status_code == 200
    assert (restored.get_json()["version"], restored.get_json()["content"]) == (4, "one")
    assert deps["realtime"].broadcasts[-1]["version"] == 4

    versions = client.get(base + "/versions", headers=owner).get_json()
    assert [v["number"] for v in versions] == [4, 3, 2, 1]
    assert versions[0]["restoredFrom"] == 2
