"""In-memory implementations of the repositories, for unit tests.

Same interface and rules as PostgreSQL; data lives in dicts and starts empty.
With fail=True every method raises ServiceUnavailableError (a database that is down).
"""
import threading
import uuid
from dataclasses import replace

from ..domain.collaborator import Collaborator
from ..domain.document import Document
from ..errors import ServiceUnavailableError


class MemoryDocumentRepository:
    """Stores plain snapshots, so every get returns a fresh Document (like a database would)."""

    def __init__(self, fail=False):
        self.fail = fail
        self._docs = {}        # doc id -> snapshot dict
        self._versions = {}    # doc id -> {number: Version}
        self._lock = threading.Lock()

    # Simulates a database that is down
    def _check(self):
        if self.fail:
            raise ServiceUnavailableError()

    # Copies a Document into a plain dict for storage
    @staticmethod
    def _snapshot(doc):
        return {
            "id": doc.id, "owner_id": doc.owner_id, "title": doc.title, "content": doc.content,
            "version": doc.version, "created_at": doc.created_at, "updated_at": doc.updated_at,
            "collaborators": {c.user_id: c.level for c in doc.collaborators},
        }

    # Lists the documents the user owns or collaborates on, with access
    def list_for_user(self, user_id):
        self._check()
        user_id = str(user_id)
        result = []
        with self._lock:
            for d in self._docs.values():
                if d["owner_id"] == user_id:
                    access = "owner"
                elif user_id in d["collaborators"]:
                    access = d["collaborators"][user_id].value
                else:
                    continue
                result.append({"id": d["id"], "title": d["title"], "updated_at": d["updated_at"], "access": access})
        # Newest first
        result.sort(key=lambda d: d["updated_at"], reverse=True)
        return result

    # Returns a fresh Document built from the snapshot, or None
    def get(self, doc_id):
        self._check()
        with self._lock:
            d = self._docs.get(str(doc_id))
            if d is None:
                return None
            d = dict(d)
        return Document(
            d["id"], d["owner_id"], d["title"], d["content"], d["version"],
            [Collaborator(u, level) for u, level in d["collaborators"].items()],
            d["created_at"], d["updated_at"],
        )

    # Stores a new document and its first version
    def add(self, document, first_version):
        self._check()
        with self._lock:
            self._docs[document.id] = self._snapshot(document)
            self._versions[document.id] = {first_version.number: first_version}

    # Saves new content only if the stored version still matches
    def save_content(self, document, version, expected_version):
        self._check()
        with self._lock:
            stored = self._docs.get(document.id)
            if stored is None or stored["version"] != expected_version:
                return False
            stored.update(content=document.content, version=document.version, updated_at=document.updated_at)
            self._versions[document.id][version.number] = version
            return True

    # Replaces the document's collaborators
    def save_collaborators(self, document):
        self._check()
        with self._lock:
            self._docs[document.id]["collaborators"] = {c.user_id: c.level for c in document.collaborators}

    # Versions newest first, with content left out
    def list_versions(self, doc_id):
        self._check()
        with self._lock:
            versions = list(self._versions.get(str(doc_id), {}).values())
        versions.sort(key=lambda v: v.number, reverse=True)
        return [replace(v, content="") for v in versions]

    # One version with its content, or None
    def get_version(self, doc_id, number):
        self._check()
        with self._lock:
            return self._versions.get(str(doc_id), {}).get(number)

    # Health check: fails only in fail mode
    def ping(self):
        self._check()


# In-memory users, keyed by id
class MemoryUserRepository:
    def __init__(self, fail=False):
        self.fail = fail
        self._users = {}
        self._lock = threading.Lock()

    # Simulates a database that is down
    def _check(self):
        if self.fail:
            raise ServiceUnavailableError()

    # Adds a user unless the email is taken; returns id and email
    def create(self, email, password_hash):
        self._check()
        with self._lock:
            if any(u["email"] == email for u in self._users.values()):
                return None
            user = {"id": str(uuid.uuid4()), "email": email, "password_hash": password_hash}
            self._users[user["id"]] = user
        return {"id": user["id"], "email": user["email"]}

    # Finds a user (with password hash) by email
    def get_by_email(self, email):
        self._check()
        with self._lock:
            for user in self._users.values():
                if user["email"] == email:
                    return dict(user)
        return None

    # Finds a user by id, without the password hash
    def get_by_id(self, user_id):
        self._check()
        with self._lock:
            user = self._users.get(str(user_id))
        return None if user is None else {"id": user["id"], "email": user["email"]}
