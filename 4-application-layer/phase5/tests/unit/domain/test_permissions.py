"""The permission model (Decision 4): levels x operations, grant rules, special cases."""
from datetime import datetime, timezone

import pytest

from collabdocs.domain.access_level import AccessLevel
from collabdocs.domain.collaborator import Collaborator
from collabdocs.domain.document import Document
from collabdocs.domain.errors import CollaboratorNotFound, InvalidShare, PermissionDenied
from collabdocs.domain.events import AccessRevoked, DocumentShared

NOW = datetime(2026, 11, 22, tzinfo=timezone.utc)
EDITOR, VIEWER, OWNER = AccessLevel.EDITOR, AccessLevel.VIEWER, AccessLevel.OWNER


def shared_doc():
    return Document("d1", "owner", "Notes", collaborators=[
        Collaborator("ed", EDITOR), Collaborator("vi", VIEWER),
    ])


# Decision 4 as a table: user -> (read, edit, restore, share)
TABLE = {
    "owner":    (True,  True,  True,  True),
    "ed":       (True,  True,  True,  False),
    "vi":       (True,  False, False, False),
    "stranger": (False, False, False, False),
}


@pytest.mark.parametrize("user", TABLE)
def test_capabilities_per_level(user):
    doc = shared_doc()
    assert (doc.can_read(user), doc.can_edit(user), doc.can_restore(user), doc.can_share(user)) == TABLE[user]


def test_level_of():
    doc = shared_doc()
    assert [doc.level_of(u) for u in ("owner", "ed", "vi", "stranger")] == [OWNER, EDITOR, VIEWER, None]


@pytest.mark.parametrize("user", ["vi", "stranger"])
def test_who_cannot_edit_is_denied(user):
    with pytest.raises(PermissionDenied):
        shared_doc().edit(user, "x", 1, NOW)


def test_editor_can_edit():
    assert shared_doc().edit("ed", "x", 1, NOW).saved_by == "ed"


@pytest.mark.parametrize("level", [EDITOR, VIEWER])
def test_owner_grants_editor_or_viewer(level):
    doc = Document("d1", "owner", "Notes")
    doc.share("owner", "new", level, NOW)
    assert doc.level_of("new") == level
    assert doc.pull_events() == [DocumentShared("d1", "owner", NOW, "new", level)]


def test_nobody_grants_owner():
    with pytest.raises(InvalidShare, match="editor or viewer"):
        shared_doc().share("owner", "new", OWNER, NOW)


@pytest.mark.parametrize("user, level", [("ed", EDITOR), ("ed", VIEWER), ("vi", VIEWER), ("stranger", VIEWER)])
def test_only_the_owner_shares(user, level):
    with pytest.raises(PermissionDenied):
        shared_doc().share(user, "new", level, NOW)


def test_the_owner_cannot_be_a_collaborator():
    with pytest.raises(InvalidShare, match="owner cannot be a collaborator"):
        shared_doc().share("owner", "owner", EDITOR, NOW)


def test_sharing_again_replaces_the_level():
    doc = shared_doc()
    doc.share("owner", "vi", EDITOR, NOW)
    assert doc.level_of("vi") == EDITOR
    assert len([c for c in doc.collaborators if c.user_id == "vi"]) == 1


def test_revoke_removes_access():
    doc = shared_doc()
    doc.revoke("owner", "ed", NOW)
    assert not doc.can_read("ed")
    assert doc.pull_events() == [AccessRevoked("d1", "owner", NOW, "ed")]


def test_revoke_rules():
    with pytest.raises(CollaboratorNotFound):
        shared_doc().revoke("owner", "stranger", NOW)
    with pytest.raises(PermissionDenied):
        shared_doc().revoke("ed", "vi", NOW)
