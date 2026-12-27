import os
import threading
import uuid

import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost")
API = BASE_URL + "/api/documents"


def create(title="Test doc"):
    res = requests.post(API, json={"title": title})
    assert res.status_code == 201
    return res.json()


# --- FR1 (acceptance 1): the deployed stack is up and serving ---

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

def test_create_document():
    doc = create("Create test")
    assert doc["title"] == "Create test"
    assert doc["content"] == ""
    assert doc["version"] == 1
    uuid.UUID(doc["id"])


def test_create_with_empty_title_returns_400():
    assert requests.post(API, json={"title": "   "}).status_code == 400


def test_get_document():
    doc = create()
    res = requests.get(f"{API}/{doc['id']}")
    assert res.status_code == 200
    assert res.json() == doc


def test_get_unknown_or_invalid_id_returns_404():
    assert requests.get(f"{API}/{uuid.uuid4()}").status_code == 404
    assert requests.get(f"{API}/not-a-uuid").status_code == 404


def test_update_increments_version():
    doc = create()
    res = requests.put(f"{API}/{doc['id']}", json={"content": "hello", "version": 1})
    assert res.status_code == 200
    assert res.json()["content"] == "hello"
    assert res.json()["version"] == 2


def test_update_without_version_returns_400():
    doc = create()
    assert requests.put(f"{API}/{doc['id']}", json={"content": "x"}).status_code == 400


def test_list_is_sorted_by_last_update():
    first = create("First")
    create("Second")
    requests.put(f"{API}/{first['id']}", json={"content": "newer", "version": 1})
    ids = [d["id"] for d in requests.get(API).json()]
    assert ids[0] == first["id"]


# --- FR3 (acceptance 3): concurrent saves do not silently lose content ---

def test_save_with_stale_version_returns_409_with_current():
    doc = create()
    requests.put(f"{API}/{doc['id']}", json={"content": "first save", "version": 1})

    res = requests.put(f"{API}/{doc['id']}", json={"content": "stale save", "version": 1})
    assert res.status_code == 409
    assert res.json()["current"]["content"] == "first save"
    assert res.json()["current"]["version"] == 2


def test_two_simultaneous_saves_one_wins_one_conflicts():
    doc = create()
    barrier = threading.Barrier(2)
    results = {}

    def save(name):
        barrier.wait()  # release both requests at the same moment
        results[name] = requests.put(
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
    stored = requests.get(f"{API}/{doc['id']}").json()
    assert stored["content"] == f"saved by {winner}"
    assert stored["version"] == 2


# --- FR4: metrics are available without reading logs ---

def test_metrics_has_expected_fields():
    data = requests.get(BASE_URL + "/metrics").json()
    for field in ("instance", "uptime_seconds", "requests_total",
                  "errors_5xx_total", "conflicts_409_total", "latency_ms"):
        assert field in data
    assert set(data["latency_ms"]) == {"p50", "p95"}
