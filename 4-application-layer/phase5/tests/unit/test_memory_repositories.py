import uuid
from datetime import datetime, timedelta, timezone

import pytest

from collabdocs.domain.access_level import AccessLevel
from collabdocs.domain.document import Document
from collabdocs.errors import ServiceUnavailableError
from collabdocs.infrastructure.memory_repositories import MemoryDocumentRepository, MemoryUserRepository

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)


def new_doc(owner="owner-1", title="Notes", at=NOW):
    doc, first = Document.create(str(uuid.uuid4()), owner, title, at)
    return doc, first


def test_add_and_get_returns_a_fresh_document():
    repo = MemoryDocumentRepository()
    doc, first = new_doc()
    repo.add(doc, first)
    loaded = repo.get(doc.id)
    assert (loaded.title, loaded.content, loaded.version, loaded.owner_id) == ("Notes", "", 1, "owner-1")
    assert loaded is not doc
    assert repo.get("missing-id") is None


def test_list_includes_shared_documents_with_access_newest_first():
    repo = MemoryDocumentRepository()
    first, v = new_doc("owner-1", "First", NOW)
    repo.add(first, v)
    second, v = new_doc("owner-1", "Second", NOW + timedelta(seconds=1))
    repo.add(second, v)
    theirs, v = new_doc("owner-2", "Shared with me", NOW + timedelta(seconds=2))
    theirs.share("owner-2", "owner-1", AccessLevel.VIEWER, NOW)
    repo.add(theirs, v)
    repo.save_collaborators(theirs)
    hidden, v = new_doc("owner-2", "Not shared", NOW + timedelta(seconds=3))
    repo.add(hidden, v)

    listed = [(d["title"], d["access"]) for d in repo.list_for_user("owner-1")]
    assert listed == [("Shared with me", "viewer"), ("Second", "owner"), ("First", "owner")]


def test_save_content_with_current_version_stores_document_and_version():
    repo = MemoryDocumentRepository()
    doc, first = new_doc()
    repo.add(doc, first)
    v2 = doc.edit("owner-1", "hello", 1, NOW)
    assert repo.save_content(doc, v2, 1) is True
    assert (repo.get(doc.id).content, repo.get(doc.id).version) == ("hello", 2)
    assert repo.get_version(doc.id, 2).content == "hello"


def test_save_content_with_stale_expected_version_writes_nothing():
    repo = MemoryDocumentRepository()
    doc, first = new_doc()
    repo.add(doc, first)
    a, b = repo.get(doc.id), repo.get(doc.id)        # two instances load the same version
    assert repo.save_content(a, a.edit("owner-1", "a", 1, NOW), 1) is True
    assert repo.save_content(b, b.edit("owner-1", "b", 1, NOW), 1) is False
    assert repo.get(doc.id).content == "a"
    assert [v.number for v in repo.list_versions(doc.id)] == [2, 1]


def test_versions_are_listed_newest_first_without_content():
    repo = MemoryDocumentRepository()
    doc, first = new_doc()
    repo.add(doc, first)
    repo.save_content(doc, doc.edit("owner-1", "x", 1, NOW), 1)
    listed = repo.list_versions(doc.id)
    assert [(v.number, v.content) for v in listed] == [(2, ""), (1, "")]
    assert repo.get_version(doc.id, 2).content == "x"
    assert repo.get_version(doc.id, 9) is None


def test_collaborators_are_replaced():
    repo = MemoryDocumentRepository()
    doc, first = new_doc()
    repo.add(doc, first)
    doc.share("owner-1", "u2", AccessLevel.EDITOR, NOW)
    repo.save_collaborators(doc)
    assert repo.get(doc.id).level_of("u2") == AccessLevel.EDITOR
    doc.revoke("owner-1", "u2", NOW)
    repo.save_collaborators(doc)
    assert repo.get(doc.id).level_of("u2") is None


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
    lambda r: r.list_for_user("o"),
    lambda r: r.add(*new_doc()),
    lambda r: r.get("d"),
    lambda r: r.save_content(*new_doc(), 1),
    lambda r: r.save_collaborators(new_doc()[0]),
    lambda r: r.list_versions("d"),
    lambda r: r.get_version("d", 1),
    lambda r: r.ping(),
])
def test_failing_document_repository_raises_service_unavailable(call):
    with pytest.raises(ServiceUnavailableError):
        call(MemoryDocumentRepository(fail=True))


def test_failing_user_repository_raises_service_unavailable():
    with pytest.raises(ServiceUnavailableError):
        MemoryUserRepository(fail=True).get_by_email("a@example.com")
