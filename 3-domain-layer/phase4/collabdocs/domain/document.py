"""Document: the aggregate root. Every change to a document goes through it.

Inside the aggregate: title, content, version number, owner, collaborators.
Versions live outside (referenced by document id); edit and restore return
the new Version for the repository to save together with the document.
"""
from .access_level import AccessLevel
from .collaborator import Collaborator
from .errors import (
    CollaboratorNotFound,
    InvalidContent,
    InvalidShare,
    InvalidTitle,
    PermissionDenied,
    VersionConflict,
    VersionNotFound,
)
from .events import AccessRevoked, DocumentCreated, DocumentEdited, DocumentShared, VersionRestored
from .version import Version

MAX_TITLE_LENGTH = 200   # the title must be shorter than this


def _check_title(title):
    if not isinstance(title, str) or not title.strip():
        raise InvalidTitle("title is required")
    title = title.strip()
    if len(title) >= MAX_TITLE_LENGTH:
        raise InvalidTitle(f"title must be shorter than {MAX_TITLE_LENGTH} characters")
    return title


class Document:
    def __init__(self, id, owner_id, title, content="", version=1,
                 collaborators=(), created_at=None, updated_at=None):
        self.id = str(id)
        self.owner_id = str(owner_id)
        self.title = _check_title(title)
        self.content = content
        self.version = version
        self.created_at = created_at
        self.updated_at = updated_at
        self._collaborators = {c.user_id: c for c in collaborators}
        self._events = []

    @classmethod
    def create(cls, id, owner_id, title, now):
        """A new document with empty content, and its first version."""
        doc = cls(id, owner_id, title, created_at=now, updated_at=now)
        first = Version(doc.id, 1, doc.title, "", doc.owner_id, now)
        doc._events.append(DocumentCreated(doc.id, doc.owner_id, now, doc.title))
        return doc, first

    # --- The only permission questions in the system ---

    def level_of(self, user_id):
        user_id = str(user_id)
        if user_id == self.owner_id:
            return AccessLevel.OWNER
        collaborator = self._collaborators.get(user_id)
        return collaborator.level if collaborator else None

    def can_read(self, user_id):
        return self.level_of(user_id) is not None

    def can_edit(self, user_id):
        return self.level_of(user_id) in (AccessLevel.OWNER, AccessLevel.EDITOR)

    def can_restore(self, user_id):
        # Restore destroys nothing, so it is allowed to whoever may edit
        return self.can_edit(user_id)

    def can_share(self, user_id):
        return self.level_of(user_id) == AccessLevel.OWNER

    # --- Behavior ---

    def edit(self, user_id, content, base_version, now):
        if not self.can_edit(user_id):
            raise PermissionDenied()
        if not isinstance(content, str):
            raise InvalidContent("content is required")
        if base_version != self.version:
            raise VersionConflict()
        self.content = content
        self.version += 1
        self.updated_at = now
        self._events.append(DocumentEdited(self.id, str(user_id), now, self.version))
        return Version(self.id, self.version, self.title, content, str(user_id), now)

    def share(self, by, target_user_id, level, now):
        if not self.can_share(by):
            raise PermissionDenied()
        if level not in (AccessLevel.EDITOR, AccessLevel.VIEWER):
            raise InvalidShare("access must be editor or viewer")
        target_user_id = str(target_user_id)
        if target_user_id == self.owner_id:
            raise InvalidShare("the owner cannot be a collaborator")
        # Sharing again with an existing collaborator replaces their level
        self._collaborators[target_user_id] = Collaborator(target_user_id, level)
        self._events.append(DocumentShared(self.id, str(by), now, target_user_id, level))

    def revoke(self, by, target_user_id, now):
        if not self.can_share(by):
            raise PermissionDenied()
        target_user_id = str(target_user_id)
        if target_user_id not in self._collaborators:
            raise CollaboratorNotFound()
        del self._collaborators[target_user_id]
        self._events.append(AccessRevoked(self.id, str(by), now, target_user_id))

    def restore(self, by, version, now):
        """Brings back an earlier version's content as a new version. Nothing is deleted."""
        if not self.can_restore(by):
            raise PermissionDenied()
        if version.document_id != self.id:
            raise VersionNotFound()
        self.content = version.content
        self.version += 1
        self.updated_at = now
        self._events.append(VersionRestored(self.id, str(by), now, self.version, version.number))
        return Version(self.id, self.version, self.title, version.content, str(by), now,
                       restored_from=version.number)

    @property
    def collaborators(self):
        return list(self._collaborators.values())

    def pull_events(self):
        """The events recorded since the last call; clears them."""
        events, self._events = self._events, []
        return events
