import uuid

import pytest

from collabdocs.application.dtos import (
    CreateDocumentRequest,
    DocumentDetails,
    DocumentSummary,
    EditDocumentRequest,
    GetDocumentRequest,
    JoinDocumentRequest,
    ListDocumentsRequest,
    RegisterRequest,
)
from collabdocs.domain.errors import InvalidTitle, PermissionDenied
from collabdocs.domain.events import DocumentCreated, DocumentEdited
from collabdocs.errors import ConflictError, NotFoundError, ServiceUnavailableError, ValidationError
from use_case_helpers import create, env, share  # noqa: F401 (env is a fixture)


def edit(env, doc_id, content, version, user=None):
    return env.uc.edit_document.execute(EditDocumentRequest(user or env.owner, doc_id, content, version))


def test_create_returns_details_for_the_owner_and_publishes_created(env):
    doc = create(env)
    assert isinstance(doc, DocumentDetails)
    assert (doc.title, doc.version, doc.access) == ("Notes", 1, "owner")
    assert [type(e) for e in env.dispatcher.events] == [DocumentCreated]


def test_create_with_empty_title_raises_and_publishes_nothing(env):
    with pytest.raises(InvalidTitle):
        env.uc.create_document.execute(CreateDocumentRequest(env.owner, " "))
    assert env.dispatcher.published == []


def test_list_returns_summaries_including_shared(env):
    doc = create(env)
    share(env, doc.id, "b@example.com", "viewer")
    [item] = env.uc.list_documents.execute(ListDocumentsRequest(env.other))
    assert isinstance(item, DocumentSummary)
    assert (item.id, item.access) == (doc.id, "viewer")


def test_get_by_a_stranger_or_bad_id_is_not_found(env):
    doc = create(env)
    with pytest.raises(NotFoundError):
        env.uc.get_document.execute(GetDocumentRequest(env.other, doc.id))
    with pytest.raises(NotFoundError):
        env.uc.get_document.execute(GetDocumentRequest(env.owner, "not-a-uuid"))


def test_edit_saves_and_publishes_edited_with_the_saved_document(env):
    doc = create(env)
    env.dispatcher.published.clear()
    saved = edit(env, doc.id, "hello", 1)
    assert (saved.version, saved.content, saved.access) == (2, "hello", "owner")
    [(event, document)] = env.dispatcher.published
    assert isinstance(event, DocumentEdited) and event.version == 2
    assert document.content == "hello"


def test_stale_edit_raises_conflict_with_current_and_publishes_nothing(env):
    doc = create(env)
    edit(env, doc.id, "first", 1)
    env.dispatcher.published.clear()
    with pytest.raises(ConflictError) as raised:
        edit(env, doc.id, "second", 1)
    assert raised.value.current.content == "first"
    assert raised.value.current.access is None
    assert env.dispatcher.published == []


def test_failed_save_publishes_nothing(env):
    doc = create(env)
    env.dispatcher.published.clear()
    env.documents.fail = True
    with pytest.raises(ServiceUnavailableError):
        edit(env, doc.id, "x", 1)
    assert env.dispatcher.published == []


def test_viewer_cannot_edit(env):
    doc = create(env)
    share(env, doc.id, "b@example.com", "viewer")
    with pytest.raises(PermissionDenied):
        edit(env, doc.id, "x", 1, user=env.other)


@pytest.mark.parametrize("body, field, message", [
    ({"version": 1}, "content", "content is required"),
    ({"content": "x"}, "version", "version must be an integer"),
    ({"content": "x", "version": True}, "version", "version must be an integer"),
    (None, "content", "content is required"),
])
def test_edit_request_parse_errors_carry_the_field(body, field, message):
    with pytest.raises(ValidationError) as raised:
        EditDocumentRequest.parse("u", "d", body)
    assert (raised.value.message, raised.value.fields) == (message, {field: message})


def test_register_request_normalizes_and_validates():
    assert RegisterRequest.parse({"email": " A@B.com ", "password": "password123"}).email == "a@b.com"
    with pytest.raises(ValidationError):
        RegisterRequest.parse({"email": "x", "password": "password123"})
    with pytest.raises(ValidationError):
        RegisterRequest.parse({"email": "a@b.com", "password": "short"})


def test_join_for_owner_collaborator_stranger_and_bad_ids(env):
    doc = create(env)
    share(env, doc.id, "b@example.com", "viewer")
    join = env.uc.join_document.execute
    assert join(JoinDocumentRequest(env.owner, doc.id)) is True
    assert join(JoinDocumentRequest(env.other, doc.id)) is True
    assert join(JoinDocumentRequest(env.third, doc.id)) is False
    assert join(JoinDocumentRequest(env.owner, "not-a-uuid")) is False
    assert join(JoinDocumentRequest(env.owner, str(uuid.uuid4()))) is False
