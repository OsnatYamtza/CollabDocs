import pytest

from collabdocs.application.dtos import CollaboratorList, ListCollaboratorsRequest, RevokeAccessRequest
from collabdocs.domain.errors import CollaboratorNotFound, InvalidShare, PermissionDenied
from collabdocs.domain.events import AccessRevoked, DocumentShared
from collabdocs.errors import NotFoundError
from use_case_helpers import create, env, share  # noqa: F401 (env is a fixture)


def test_share_returns_collaborators_sorted_by_email_and_publishes_shared(env):
    doc = create(env)
    env.dispatcher.published.clear()
    share(env, doc.id, "c@example.com", "viewer")
    result = share(env, doc.id, "b@example.com", "editor")
    assert isinstance(result, CollaboratorList)
    assert result.owner.email == "a@example.com"
    assert [(c.email, c.access) for c in result.collaborators] == [("b@example.com", "editor"), ("c@example.com", "viewer")]
    assert [type(e) for e in env.dispatcher.events] == [DocumentShared, DocumentShared]


def test_viewer_sharing_is_denied_before_the_email_lookup(env):
    doc = create(env)
    share(env, doc.id, "b@example.com", "viewer")
    with pytest.raises(PermissionDenied):
        share(env, doc.id, "nobody@example.com", "viewer", by=env.other)


def test_share_errors(env):
    doc = create(env)
    with pytest.raises(NotFoundError):
        share(env, doc.id, "nobody@example.com", "editor")
    with pytest.raises(InvalidShare):
        share(env, doc.id, "a@example.com", "editor")
    with pytest.raises(InvalidShare):
        share(env, doc.id, "b@example.com", "owner")


def test_list_collaborators_for_any_reader(env):
    doc = create(env)
    share(env, doc.id, "b@example.com", "viewer")
    result = env.uc.list_collaborators.execute(ListCollaboratorsRequest(env.other, doc.id))
    assert [c.user_id for c in result.collaborators] == [env.other]
    with pytest.raises(NotFoundError):
        env.uc.list_collaborators.execute(ListCollaboratorsRequest(env.third, doc.id))


def test_revoke_publishes_revoked_and_removes_access(env):
    doc = create(env)
    share(env, doc.id, "b@example.com", "editor")
    env.dispatcher.published.clear()
    assert env.uc.revoke_access.execute(RevokeAccessRequest(env.owner, doc.id, env.other)) is None
    assert [type(e) for e in env.dispatcher.events] == [AccessRevoked]
    with pytest.raises(CollaboratorNotFound):
        env.uc.revoke_access.execute(RevokeAccessRequest(env.owner, doc.id, env.other))
