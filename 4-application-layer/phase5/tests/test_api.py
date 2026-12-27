import os
import threading
import time
import uuid

import jwt
import pytest
import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost")
API = BASE_URL + "/api/documents"
AUTH = BASE_URL + "/api/auth"
PASSWORD = "password123"


def register(email=None):
    """Registers a fresh user and returns (email, token)."""
    email = email or f"user-{uuid.uuid4().hex[:12]}@example.com"
    res = requests.post(AUTH + "/register", json={"email": email, "password": PASSWORD})
    assert res.status_code == 201
    return email, res.json()["token"]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def user():
    """A requests session already logged in as a fresh user."""
    _, token = register()
    session = requests.Session()
    session.headers.update(bearer(token))
    return session


def create(session, title="Test doc"):
    res = session.post(API, json={"title": title})
    assert res.status_code == 201
    return res.json()


# ================= Phase 1 tests, updated to send credentials =================

# --- FR1 (Phase 1 acceptance 1): the deployed stack is up and serving ---

def test_healthz_is_healthy():
    res = requests.get(BASE_URL + "/healthz")
    assert res.status_code == 200
    assert res.json()["status"] == "healthy"
    assert res.json()["db"] == "ok"


def test_list_page_is_served():
    res = requests.get(BASE_URL + "/")
    assert res.status_code == 200
    assert "CollabDocs" in res.text


# --- Basic API ---

def test_create_document(user):
    doc = create(user, "Create test")
    assert doc["title"] == "Create test"
    assert doc["content"] == ""
    assert doc["version"] == 1
    uuid.UUID(doc["id"])


def test_create_with_empty_title_returns_400(user):
    assert user.post(API, json={"title": "   "}).status_code == 400


def test_get_document(user):
    doc = create(user)
    res = user.get(f"{API}/{doc['id']}")
    assert res.status_code == 200
    assert res.json() == doc


def test_get_unknown_or_invalid_id_returns_404(user):
    assert user.get(f"{API}/{uuid.uuid4()}").status_code == 404
    assert user.get(f"{API}/not-a-uuid").status_code == 404


def test_update_increments_version(user):
    doc = create(user)
    res = user.put(f"{API}/{doc['id']}", json={"content": "hello", "version": 1})
    assert res.status_code == 200
    assert res.json()["content"] == "hello"
    assert res.json()["version"] == 2


def test_update_without_version_returns_400(user):
    doc = create(user)
    assert user.put(f"{API}/{doc['id']}", json={"content": "x"}).status_code == 400


def test_list_is_sorted_by_last_update(user):
    first = create(user, "First")
    create(user, "Second")
    user.put(f"{API}/{first['id']}", json={"content": "newer", "version": 1})
    ids = [d["id"] for d in user.get(API).json()]
    assert ids[0] == first["id"]


# --- FR3 (Phase 1 acceptance 3): concurrent saves do not silently lose content ---

def test_save_with_stale_version_returns_409_with_current(user):
    doc = create(user)
    user.put(f"{API}/{doc['id']}", json={"content": "first save", "version": 1})

    res = user.put(f"{API}/{doc['id']}", json={"content": "stale save", "version": 1})
    assert res.status_code == 409
    assert res.json()["details"]["current"]["content"] == "first save"
    assert res.json()["details"]["current"]["version"] == 2


def test_two_simultaneous_saves_one_wins_one_conflicts(user):
    doc = create(user)
    barrier = threading.Barrier(2)
    results = {}

    def save(name):
        barrier.wait()  # release both requests at the same moment
        results[name] = user.put(
            f"{API}/{doc['id']}", json={"content": f"saved by {name}", "version": 1}
        )

    threads = [threading.Thread(target=save, args=(name,)) for name in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    codes = sorted(r.status_code for r in results.values())
    assert codes == [200, 409]

    winner = next(name for name, r in results.items() if r.status_code == 200)
    stored = user.get(f"{API}/{doc['id']}").json()
    assert stored["content"] == f"saved by {winner}"
    assert stored["version"] == 2


# --- FR4: metrics are available without reading logs ---

def test_metrics_has_expected_fields():
    data = requests.get(BASE_URL + "/metrics").json()
    for field in ("instance", "uptime_seconds", "requests_total",
                  "errors_5xx_total", "conflicts_409_total", "latency_ms"):
        assert field in data
    assert set(data["latency_ms"]) == {"p50", "p95"}


# ================= Phase 2 tests =================

# --- Acceptance 1 (FR1): register, log in, log out ---

def test_register_returns_token_and_user():
    email = f"new-{uuid.uuid4().hex[:12]}@example.com"
    res = requests.post(AUTH + "/register", json={"email": email, "password": PASSWORD})
    assert res.status_code == 201
    assert res.json()["user"]["email"] == email
    assert res.json()["token"]


def test_register_twice_returns_409():
    email, _ = register()
    res = requests.post(AUTH + "/register", json={"email": email, "password": PASSWORD})
    assert res.status_code == 409


def test_register_with_invalid_input_returns_400():
    assert requests.post(AUTH + "/register", json={"email": "no-at-sign", "password": PASSWORD}).status_code == 400
    assert requests.post(AUTH + "/register", json={"email": "a@b.com", "password": "short"}).status_code == 400


def test_login_with_correct_password():
    email, _ = register()
    res = requests.post(AUTH + "/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200
    token = res.json()["token"]
    me = requests.get(AUTH + "/me", headers=bearer(token))
    assert me.status_code == 200
    assert me.json()["email"] == email


def test_login_with_wrong_password_or_unknown_email_returns_401():
    email, _ = register()
    wrong = requests.post(AUTH + "/login", json={"email": email, "password": "wrong-password"})
    unknown = requests.post(AUTH + "/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert wrong.status_code == 401
    assert unknown.status_code == 401
    # Phase 5 envelope: compare message and code (the request ID differs per request)
    assert [(r.json()["error"], r.json()["code"]) for r in (wrong, unknown)] == [("invalid email or password", "unauthenticated")] * 2


def test_logout_returns_204():
    _, token = register()
    assert requests.post(AUTH + "/logout", headers=bearer(token)).status_code == 204


# --- Acceptance 2 (FR1): unauthenticated document requests fail clearly ---

def expired_token():
    # Signed with a wrong secret and already expired: invalid either way
    claims = {"sub": str(uuid.uuid4()), "exp": int(time.time()) - 60}
    return jwt.encode(claims, "not-the-secret", algorithm="HS256")


@pytest.mark.parametrize("headers", [
    {},
    {"Authorization": "Bearer not-a-jwt"},
    {"Authorization": f"Bearer {expired_token()}"},
])
def test_document_routes_reject_unauthenticated_requests(headers):
    doc_url = f"{API}/{uuid.uuid4()}"
    responses = [
        requests.get(API, headers=headers),
        requests.post(API, json={"title": "x"}, headers=headers),
        requests.get(doc_url, headers=headers),
        requests.put(doc_url, json={"content": "x", "version": 1}, headers=headers),
    ]
    for res in responses:
        assert res.status_code == 401
        assert (res.json()["error"], res.json()["code"]) == ("authentication required", "unauthenticated")


# --- Acceptance 4 (FR2): a user cannot reach another user's documents ---

def test_user_cannot_list_read_edit_or_delete_another_users_document():
    _, token_a = register()
    _, token_b = register()
    doc = requests.post(API, json={"title": "A's secret"}, headers=bearer(token_a)).json()
    doc_url = f"{API}/{doc['id']}"

    listed = requests.get(API, headers=bearer(token_b)).json()
    assert doc["id"] not in [d["id"] for d in listed]
    assert requests.get(doc_url, headers=bearer(token_b)).status_code == 404
    assert requests.put(doc_url, json={"content": "hacked", "version": 1},
                        headers=bearer(token_b)).status_code == 404
    # There is no delete route at all
    assert requests.delete(doc_url, headers=bearer(token_b)).status_code == 405

    # A's document is unchanged
    after = requests.get(doc_url, headers=bearer(token_a)).json()
    assert after["content"] == "" and after["version"] == 1
