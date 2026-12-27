import os
import threading
import time
import uuid

import pytest
import requests
import socketio

BASE_URL = os.environ.get("BASE_URL", "http://localhost")
API = BASE_URL + "/api/documents"


def register():
    email = f"rt-{uuid.uuid4().hex[:12]}@example.com"
    res = requests.post(BASE_URL + "/api/auth/register", json={"email": email, "password": "password123"})
    assert res.status_code == 201
    return res.json()["token"]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def create(token, title="Realtime doc"):
    res = requests.post(API, json={"title": title}, headers=bearer(token))
    assert res.status_code == 201
    return res.json()


class Viewer:
    """A real-time session viewing one document; records every update it receives."""

    def __init__(self, token):
        self.client = socketio.Client(reconnection=False)
        self.updates = []
        self.received = threading.Event()

        @self.client.on("document_updated")
        def on_update(doc):
            self.updates.append((time.perf_counter(), doc))
            self.received.set()

        self.client.connect(BASE_URL, auth={"token": token}, transports=["websocket"], wait_timeout=5)

    def join(self, doc_id):
        return self.client.call("join", {"documentId": doc_id}, timeout=5)

    def close(self):
        self.client.disconnect()


# --- Acceptance 3: the real-time channel rejects unauthenticated connections ---

@pytest.mark.parametrize("auth", [None, {"token": "not-a-jwt"}])
def test_connection_without_valid_token_is_refused(auth):
    client = socketio.Client(reconnection=False)
    with pytest.raises(socketio.exceptions.ConnectionError):
        client.connect(BASE_URL, auth=auth, transports=["websocket"], wait_timeout=5)


# --- Acceptance 4 (FR2): cannot join another user's document ---

def test_cannot_join_another_users_document():
    doc = create(register())
    other = Viewer(register())
    try:
        assert other.join(doc["id"]) == {"ok": False, "error": "document not found"}
    finally:
        other.close()


# --- Acceptances 5 and 6 (FR3, NFR2): peers see edits within 500 ms, isolated per document ---

def test_peer_sees_edits_within_500ms_and_other_documents_do_not():
    token = register()
    doc = create(token)
    other_doc = create(token, "Other doc")

    peer = Viewer(token)        # a second session on the same document
    outsider = Viewer(token)    # a session on a different document
    try:
        assert peer.join(doc["id"]) == {"ok": True}
        assert outsider.join(other_doc["id"]) == {"ok": True}

        latencies_ms = []
        version = doc["version"]
        for i in range(20):
            peer.received.clear()
            sent = time.perf_counter()
            res = requests.put(f"{API}/{doc['id']}", json={"content": f"edit {i}", "version": version},
                               headers=bearer(token))
            assert res.status_code == 200
            version = res.json()["version"]
            assert peer.received.wait(timeout=2), f"edit {i} never reached the peer"
            arrived, received_doc = peer.updates[-1]
            assert received_doc["content"] == f"edit {i}"
            latencies_ms.append((arrived - sent) * 1000)

        latencies_ms.sort()
        p95 = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
        print(f"edit-to-peer p95 = {p95:.1f} ms")
        assert p95 < 500

        # Isolation: the session on the other document got nothing
        time.sleep(1)
        assert outsider.updates == []
    finally:
        peer.close()
        outsider.close()
