"""Use case test fixtures: in-memory repositories, a recording dispatcher, a fixed clock.
No Flask, no database, no real-time server (NFR3)."""
import itertools
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from collabdocs.app_factory import build_use_cases
from collabdocs.application.dispatcher import RecordingDispatcher
from collabdocs.application.documents import CreateDocument
from collabdocs.application.dtos import CreateDocumentRequest, ShareDocumentRequest
from collabdocs.infrastructure.memory_repositories import MemoryDocumentRepository, MemoryUserRepository

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def env():
    documents, users, dispatcher = MemoryDocumentRepository(), MemoryUserRepository(), RecordingDispatcher()
    uc = build_use_cases(documents, users, dispatcher)
    # A fixed clock and predictable ids for the use cases that need them
    ids = (str(uuid.UUID(int=i)) for i in itertools.count(1))
    uc.create_document = CreateDocument(documents, dispatcher, lambda: NOW, lambda: next(ids))
    owner = users.create("a@example.com", "hash")["id"]
    other = users.create("b@example.com", "hash")["id"]
    third = users.create("c@example.com", "hash")["id"]
    return SimpleNamespace(documents=documents, users=users, dispatcher=dispatcher, uc=uc,
                           owner=owner, other=other, third=third)


def create(env, title="Notes"):
    return env.uc.create_document.execute(CreateDocumentRequest(env.owner, title))


def share(env, doc_id, email, access, by=None):
    return env.uc.share_document.execute(ShareDocumentRequest(by or env.owner, doc_id, email, access))
