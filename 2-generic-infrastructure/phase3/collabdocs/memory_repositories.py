"""In-memory implementations of the repositories, for unit tests.

Same interface and rules as PostgreSQL; data lives in dicts and starts empty.
With fail=True every method raises ServiceUnavailableError (a database that is down).
"""
import threading
import uuid
from datetime import datetime, timezone

from .errors import ServiceUnavailableError


class MemoryDocumentRepository:
    def __init__(self, fail=False):
        self.fail = fail
        self._docs = {}
        self._lock = threading.Lock()

    def _check(self):
        if self.fail:
            raise ServiceUnavailableError()

    def list_by_owner(self, owner_id):
        self._check()
        with self._lock:
            mine = [d for d in self._docs.values() if str(d["owner_id"]) == str(owner_id)]
        mine.sort(key=lambda d: d["updated_at"], reverse=True)
        return [{"id": d["id"], "title": d["title"], "updated_at": d["updated_at"]} for d in mine]

    def create(self, owner_id, title):
        self._check()
        now = datetime.now(timezone.utc)
        doc = {
            "id": str(uuid.uuid4()),
            "owner_id": str(owner_id),
            "title": title,
            "content": "",
            "version": 1,
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            self._docs[doc["id"]] = doc
        return dict(doc)

    def get(self, doc_id, owner_id):
        self._check()
        with self._lock:
            doc = self._docs.get(str(doc_id))
            if doc is None or doc["owner_id"] != str(owner_id):
                return None
            return dict(doc)

    def update_content(self, doc_id, owner_id, content, version):
        self._check()
        with self._lock:
            doc = self._docs.get(str(doc_id))
            if doc is None or doc["owner_id"] != str(owner_id) or doc["version"] != version:
                return None
            doc["content"] = content
            doc["version"] += 1
            doc["updated_at"] = datetime.now(timezone.utc)
            return dict(doc)

    def ping(self):
        self._check()


class MemoryUserRepository:
    def __init__(self, fail=False):
        self.fail = fail
        self._users = {}
        self._lock = threading.Lock()

    def _check(self):
        if self.fail:
            raise ServiceUnavailableError()

    def create(self, email, password_hash):
        self._check()
        with self._lock:
            if any(u["email"] == email for u in self._users.values()):
                return None
            user = {"id": str(uuid.uuid4()), "email": email, "password_hash": password_hash}
            self._users[user["id"]] = user
        return {"id": user["id"], "email": user["email"]}

    def get_by_email(self, email):
        self._check()
        with self._lock:
            for user in self._users.values():
                if user["email"] == email:
                    return dict(user)
        return None

    def get_by_id(self, user_id):
        self._check()
        with self._lock:
            user = self._users.get(str(user_id))
        return None if user is None else {"id": user["id"], "email": user["email"]}
