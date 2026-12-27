import pytest

from collabdocs.application.dtos import (
    EditDocumentRequest,
    GetVersionRequest,
    ListVersionsRequest,
    RestoreVersionRequest,
    VersionDetails,
    VersionSummary,
)
from collabdocs.domain.errors import PermissionDenied
from collabdocs.domain.events import VersionRestored
from collabdocs.errors import NotFoundError
from use_case_helpers import create, env, share  # noqa: F401 (env is a fixture)


def two_edits(env):
    doc = create(env)
    env.uc.edit_document.execute(EditDocumentRequest(env.owner, doc.id, "one", 1))
    env.uc.edit_document.execute(EditDocumentRequest(env.owner, doc.id, "two", 2))
    return doc


def test_list_versions_newest_first_without_content(env):
    doc = two_edits(env)
    versions = env.uc.list_versions.execute(ListVersionsRequest(env.owner, doc.id))
    assert all(isinstance(v, VersionSummary) for v in versions)
    assert [v.number for v in versions] == [3, 2, 1]
    assert versions[0].saved_by.email == "a@example.com"
    assert not hasattr(versions[0], "content")


def test_get_version_with_content(env):
    doc = two_edits(env)
    v = env.uc.get_version.execute(GetVersionRequest(env.owner, doc.id, "2"))
    assert isinstance(v, VersionDetails)
    assert v.content == "one"


@pytest.mark.parametrize("number", ["9", "abc", "-1"])
def test_unknown_version_is_not_found(env, number):
    doc = two_edits(env)
    with pytest.raises(NotFoundError):
        env.uc.get_version.execute(GetVersionRequest(env.owner, doc.id, number))


def test_restore_creates_a_new_version_and_publishes_restored(env):
    doc = two_edits(env)
    env.dispatcher.published.clear()
    restored = env.uc.restore_version.execute(RestoreVersionRequest(env.owner, doc.id, "2"))
    assert (restored.version, restored.content, restored.access) == (4, "one", "owner")
    [event] = env.dispatcher.events
    assert isinstance(event, VersionRestored) and (event.version, event.restored_from) == (4, 2)


def test_viewer_cannot_restore(env):
    doc = two_edits(env)
    share(env, doc.id, "b@example.com", "viewer")
    with pytest.raises(PermissionDenied):
        env.uc.restore_version.execute(RestoreVersionRequest(env.other, doc.id, "2"))
