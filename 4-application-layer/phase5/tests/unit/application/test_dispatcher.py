import json
from datetime import datetime, timezone

from collabdocs.app_factory import build_use_cases
from collabdocs.application.dispatcher import EventDispatcher
from collabdocs.application.dtos import (
    CreateDocumentRequest,
    EditDocumentRequest,
    RestoreVersionRequest,
    RevokeAccessRequest,
    ShareDocumentRequest,
)
from collabdocs.application.event_handlers import subscribe_all
from collabdocs.domain.events import DocumentCreated, DocumentEdited
from collabdocs.infrastructure.fake_realtime import FakeRealtime
from collabdocs.infrastructure.memory_repositories import MemoryDocumentRepository, MemoryUserRepository
from collabdocs.presenters import document_json

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
EDITED = DocumentEdited("d", "u", NOW, 2)


def lines(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]


def test_handlers_run_in_order_for_their_event_type_only():
    calls = []
    dispatcher = EventDispatcher()
    dispatcher.subscribe(DocumentEdited, lambda e, d: calls.append("first"))
    dispatcher.subscribe(DocumentEdited, lambda e, d: calls.append("second"))
    dispatcher.subscribe(DocumentCreated, lambda e, d: calls.append("created"))
    dispatcher.publish([EDITED], "doc")
    assert calls == ["first", "second"]


def test_a_failing_handler_is_logged_and_the_next_one_still_runs(capsys):
    calls = []

    def broken(event, document):
        raise RuntimeError("socket down")

    dispatcher = EventDispatcher()
    dispatcher.subscribe(DocumentEdited, broken)
    dispatcher.subscribe(DocumentEdited, lambda e, d: calls.append("ran"))
    dispatcher.publish([EDITED], "doc")  # does not raise
    assert calls == ["ran"]
    [line] = lines(capsys)
    assert (line["level"], line["event"], line["handler"]) == ("error", "DocumentEdited", "broken")
    assert line["error"] == "RuntimeError: socket down"


def wired():
    documents, users, realtime, dispatcher = MemoryDocumentRepository(), MemoryUserRepository(), FakeRealtime(), EventDispatcher()
    subscribe_all(dispatcher, realtime, document_json)
    owner = users.create("a@example.com", "hash")["id"]
    users.create("b@example.com", "hash")
    return build_use_cases(documents, users, dispatcher), realtime, owner


def test_edit_and_restore_broadcast_once_each_and_other_actions_do_not(capsys):
    uc, realtime, owner = wired()
    doc = uc.create_document.execute(CreateDocumentRequest(owner, "Notes"))
    shared = uc.share_document.execute(ShareDocumentRequest(owner, doc.id, "b@example.com", "editor"))
    uc.revoke_access.execute(RevokeAccessRequest(owner, doc.id, shared.collaborators[0].user_id))
    assert realtime.broadcasts == []

    uc.edit_document.execute(EditDocumentRequest(owner, doc.id, "hello", 1))
    uc.restore_version.execute(RestoreVersionRequest(owner, doc.id, "1"))
    assert [(b["version"], b["content"]) for b in realtime.broadcasts] == [(2, "hello"), (3, "")]
    # Broadcasts go to every viewer, so they carry no access level
    assert all("access" not in b for b in realtime.broadcasts)


def test_every_event_writes_one_audit_line(capsys):
    uc, realtime, owner = wired()
    capsys.readouterr()
    doc = uc.create_document.execute(CreateDocumentRequest(owner, "Notes"))
    uc.edit_document.execute(EditDocumentRequest(owner, doc.id, "hello", 1))
    shared = uc.share_document.execute(ShareDocumentRequest(owner, doc.id, "b@example.com", "viewer"))
    uc.revoke_access.execute(RevokeAccessRequest(owner, doc.id, shared.collaborators[0].user_id))
    uc.restore_version.execute(RestoreVersionRequest(owner, doc.id, "1"))

    audit = [line for line in lines(capsys) if line.get("type") == "audit"]
    assert [line["event"] for line in audit] == [
        "DocumentCreated", "DocumentEdited", "DocumentShared", "AccessRevoked", "VersionRestored"]
    assert all(line["document_id"] == doc.id and line["user_id"] == owner for line in audit)
    assert audit[2]["level"] == "viewer"
