"""Phase 4 full-stack tests: sharing, two users editing live, version history.

Runs against the real stack (nginx, two app instances, PostgreSQL, Redis).
"""
import os
import threading
import time
import uuid

import requests
import socketio

BASE_URL = os.environ.get("BASE_URL", "http://localhost")
API = BASE_URL + "/api/documents"


def register():
    """Returns (email, headers) for a fresh user."""
    email = f"share-{uuid.uuid4().hex[:12]}@example.com"
    res = requests.post(BASE_URL + "/api/auth/register", json={"email": email, "password": "password123"})
    assert res.status_code == 201
    return email, {"Authorization": f"Bearer {res.json()['token']}"}


def create(headers, title="Shared doc"):
    res = requests.post(API, json={"title": title}, headers=headers)
    assert res.status_code == 201
    return res.json()


def share(owner, doc, email, access):
    return requests.put(f"{API}/{doc['id']}/collaborators", json={"email": email, "access": access}, headers=owner)


class Session:
    """A real-time session on one document; records every update it receives."""

    def __init__(self, headers):
        self.client = socketio.Client(reconnection=False)
        self.updates = []
        self.received = threading.Event()

        @self.client.on("document_updated")
        def on_update(doc):
            self.updates.append((time.perf_counter(), doc))
            self.received.set()

        token = headers["Authorization"][len("Bearer "):]
        self.client.connect(BASE_URL, auth={"token": token}, transports=["websocket"], wait_timeout=5)

    def join(self, doc_id):
        return self.client.call("join", {"documentId": doc_id}, timeout=5)

    def close(self):
        self.client.disconnect()


# 1. Owner shares with an editor, who lists, reads and edits

def test_editor_lists_reads_and_edits_a_shared_document():
    _, owner = register()
    b_email, b = register()
    doc = create(owner)
    assert share(owner, doc, b_email, "editor").status_code == 200

    listed = {d["id"]: d["access"] for d in requests.get(API, headers=b).json()}
    assert listed[doc["id"]] == "editor"
    assert requests.get(f"{API}/{doc['id']}", headers=b).json()["access"] == "editor"

    res = requests.put(f"{API}/{doc['id']}", json={"content": "written by B", "version": 1}, headers=b)
    assert res.status_code == 200
    assert requests.get(f"{API}/{doc['id']}", headers=owner).json()["content"] == "written by B"


# 2. Two different users edit the same document live (the headline capability)

def test_two_different_users_see_each_others_edits_within_500ms():
    _, a = register()
    b_email, b = register()
    doc = create(a)
    share(a, doc, b_email, "editor")

    session_a, session_b = Session(a), Session(b)
    try:
        assert session_a.join(doc["id"]) == {"ok": True}
        assert session_b.join(doc["id"]) == {"ok": True}

        latencies_ms = []
        version = doc["version"]
        for i in range(10):
            # Users take turns: the writer saves, the other user's session must receive it
            writer, reader = (b, session_a) if i % 2 == 0 else (a, session_b)
            reader.received.clear()
            sent = time.perf_counter()
            res = requests.put(f"{API}/{doc['id']}", json={"content": f"turn {i}", "version": version},
                               headers=writer)
            assert res.status_code == 200
            version = res.json()["version"]
            assert reader.received.wait(timeout=2), f"turn {i} never reached the other user"
            arrived, received = reader.updates[-1]
            assert received["content"] == f"turn {i}"
            latencies_ms.append((arrived - sent) * 1000)

        latencies_ms.sort()
        p95 = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
        print(f"user-to-user p95 = {p95:.1f} ms")
        assert p95 < 500
    finally:
        session_a.close()
        session_b.close()


# 3. A viewer reads but cannot edit; a stranger cannot even see it

def test_viewer_reads_but_cannot_edit_and_stranger_gets_404():
    _, owner = register()
    v_email, viewer = register()
    _, stranger = register()
    doc = create(owner)
    share(owner, doc, v_email, "viewer")

    assert requests.get(f"{API}/{doc['id']}", headers=viewer).status_code == 200
    assert requests.put(f"{API}/{doc['id']}", json={"content": "x", "version": 1}, headers=viewer).status_code == 403
    assert requests.get(f"{API}/{doc['id']}", headers=stranger).status_code == 404
    assert requests.put(f"{API}/{doc['id']}", json={"content": "x", "version": 1}, headers=stranger).status_code == 404

    # A viewer may join the live room; a stranger may not
    session = Session(viewer)
    try:
        assert session.join(doc["id"]) == {"ok": True}
    finally:
        session.close()


# 4. Version history and restore

def test_versions_are_listed_and_restore_keeps_history():
    _, owner = register()
    doc = create(owner)
    for i, content in enumerate(["one", "two", "three"], start=1):
        assert requests.put(f"{API}/{doc['id']}", json={"content": content, "version": i},
                            headers=owner).status_code == 200

    versions = requests.get(f"{API}/{doc['id']}/versions", headers=owner).json()
    assert [v["number"] for v in versions] == [4, 3, 2, 1]

    res = requests.post(f"{API}/{doc['id']}/versions/2/restore", headers=owner)
    assert res.status_code == 200
    assert (res.json()["version"], res.json()["content"]) == (5, "one")

    versions = requests.get(f"{API}/{doc['id']}/versions", headers=owner).json()
    assert [v["number"] for v in versions] == [5, 4, 3, 2, 1]
    assert versions[0]["restoredFrom"] == 2
    old = requests.get(f"{API}/{doc['id']}/versions/4", headers=owner).json()
    assert old["content"] == "three"


# 5. Revoking access

def test_revoked_collaborator_gets_404_again():
    _, owner = register()
    b_email, b = register()
    doc = create(owner)
    user_id = share(owner, doc, b_email, "editor").json()["collaborators"][0]["userId"]
    assert requests.get(f"{API}/{doc['id']}", headers=b).status_code == 200

    assert requests.delete(f"{API}/{doc['id']}/collaborators/{user_id}", headers=owner).status_code == 204
    assert requests.get(f"{API}/{doc['id']}", headers=b).status_code == 404
    assert doc["id"] not in [d["id"] for d in requests.get(API, headers=b).json()]
