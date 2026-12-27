"""Version history and restore (Decision 5): restore adds a version, never removes one."""
from datetime import datetime, timedelta, timezone

import pytest

from collabdocs.domain.access_level import AccessLevel
from collabdocs.domain.document import Document
from collabdocs.domain.errors import PermissionDenied, VersionNotFound
from collabdocs.domain.events import VersionRestored
from collabdocs.domain.version import Version

T0 = datetime(2026, 11, 22, tzinfo=timezone.utc)


def doc_with_history():
    """Versions 1 (empty), 2 "a", 3 "b"; returns the document and every version."""
    doc, v1 = Document.create("d1", "owner", "Notes", T0)
    doc.share("owner", "vi", AccessLevel.VIEWER, T0)
    doc.share("owner", "ed", AccessLevel.EDITOR, T0)
    v2 = doc.edit("owner", "a", 1, T0 + timedelta(seconds=1))
    v3 = doc.edit("owner", "b", 2, T0 + timedelta(seconds=2))
    doc.pull_events()
    return doc, [v1, v2, v3]


def test_restore_creates_the_next_version_with_the_old_content():
    doc, (_, v2, _) = doc_with_history()
    later = T0 + timedelta(minutes=1)
    restored = doc.restore("ed", v2, later)
    assert restored == Version("d1", 4, "Notes", "a", "ed", later, restored_from=2)
    assert (doc.content, doc.version) == ("a", 4)
    assert doc.pull_events() == [VersionRestored("d1", "ed", later, 4, 2)]


def test_earlier_versions_are_untouched():
    doc, history = doc_with_history()
    before = list(history)
    doc.restore("owner", history[1], T0)
    assert history == before   # Version is frozen; nothing to delete or change


def test_a_restore_can_be_undone_by_restoring_the_version_before_it():
    doc, (_, v2, v3) = doc_with_history()
    doc.restore("owner", v2, T0)            # version 4 = "a"
    undo = doc.restore("owner", v3, T0)     # version 5 = "b" again
    assert (undo.number, undo.content, undo.restored_from) == (5, "b", 3)


def test_restore_ignores_the_base_version():
    doc, (v1, _, _) = doc_with_history()
    doc.edit("owner", "c", 3, T0)           # someone saved; restore still builds on top
    assert doc.restore("owner", v1, T0).number == 5


def test_restoring_another_documents_version_is_not_found():
    doc, _ = doc_with_history()
    foreign = Version("other", 1, "X", "x", "owner", T0)
    with pytest.raises(VersionNotFound):
        doc.restore("owner", foreign, T0)


@pytest.mark.parametrize("user", ["vi", "stranger"])
def test_viewer_and_stranger_cannot_restore(user):
    doc, (v1, _, _) = doc_with_history()
    with pytest.raises(PermissionDenied):
        doc.restore(user, v1, T0)
    assert doc.version == 3
