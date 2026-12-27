import time

import pytest

from collabdocs.errors import ServiceUnavailableError
from collabdocs.memory_repositories import MemoryDocumentRepository, MemoryUserRepository


def test_create_and_get():
    repo = MemoryDocumentRepository()
    doc = repo.create("owner-1", "Notes")
    assert doc["title"] == "Notes"
    assert doc["content"] == ""
    assert doc["version"] == 1
    assert repo.get(doc["id"], "owner-1")["title"] == "Notes"


def test_get_filters_by_owner():
    repo = MemoryDocumentRepository()
    doc = repo.create("owner-1", "Notes")
    assert repo.get(doc["id"], "owner-2") is None
    assert repo.get("missing-id", "owner-1") is None


def test_list_is_per_owner_and_newest_first():
    repo = MemoryDocumentRepository()
    first = repo.create("owner-1", "First")
    time.sleep(0.001)
    second = repo.create("owner-1", "Second")
    repo.create("owner-2", "Someone else's")
    time.sleep(0.001)
    repo.update_content(first["id"], "owner-1", "edited", 1)

    titles = [d["title"] for d in repo.list_by_owner("owner-1")]
    assert titles == ["First", "Second"]
    assert second["id"] in [d["id"] for d in repo.list_by_owner("owner-1")]


def test_update_with_current_version_increments_it():
    repo = MemoryDocumentRepository()
    doc = repo.create("owner-1", "Notes")
    updated = repo.update_content(doc["id"], "owner-1", "hello", 1)
    assert updated["content"] == "hello"
    assert updated["version"] == 2


def test_update_with_stale_version_or_wrong_owner_returns_none():
    repo = MemoryDocumentRepository()
    doc = repo.create("owner-1", "Notes")
    repo.update_content(doc["id"], "owner-1", "first", 1)
    assert repo.update_content(doc["id"], "owner-1", "second", 1) is None
    assert repo.update_content(doc["id"], "owner-2", "third", 2) is None
    assert repo.get(doc["id"], "owner-1")["content"] == "first"


def test_returned_rows_are_copies():
    repo = MemoryDocumentRepository()
    doc = repo.create("owner-1", "Notes")
    doc["title"] = "changed outside"
    assert repo.get(doc["id"], "owner-1")["title"] == "Notes"


def test_users_create_and_find():
    repo = MemoryUserRepository()
    user = repo.create("a@example.com", "hash")
    assert set(user) == {"id", "email"}
    assert repo.get_by_email("a@example.com")["password_hash"] == "hash"
    assert repo.get_by_id(user["id"]) == user
    assert repo.get_by_email("b@example.com") is None


def test_duplicate_email_returns_none():
    repo = MemoryUserRepository()
    repo.create("a@example.com", "hash")
    assert repo.create("a@example.com", "other") is None


@pytest.mark.parametrize("call", [
    lambda r: r.list_by_owner("o"),
    lambda r: r.create("o", "t"),
    lambda r: r.get("d", "o"),
    lambda r: r.update_content("d", "o", "c", 1),
    lambda r: r.ping(),
])
def test_failing_document_repository_raises_service_unavailable(call):
    with pytest.raises(ServiceUnavailableError):
        call(MemoryDocumentRepository(fail=True))


def test_failing_user_repository_raises_service_unavailable():
    with pytest.raises(ServiceUnavailableError):
        MemoryUserRepository(fail=True).get_by_email("a@example.com")
