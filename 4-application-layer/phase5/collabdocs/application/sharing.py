"""Use cases on a document's collaborators: list, share, revoke."""
from ..domain.access_level import AccessLevel
from ..domain.errors import PermissionDenied
from ..errors import NotFoundError
from .documents import load_readable
from .mappers import collaborator_list


# Return the owner and collaborators of a readable document
class ListCollaborators:
    def __init__(self, documents, users):
        self.documents = documents
        self.users = users

    def execute(self, req):
        return collaborator_list(load_readable(self.documents, req.document_id, req.user_id), self.users)


# Give a user (found by email) access to a document
class ShareDocument:
    def __init__(self, documents, users, dispatcher, clock):
        self.documents = documents
        self.users = users
        self.dispatcher = dispatcher
        self.clock = clock

    def execute(self, req):
        # Load the document (404 if the user may not read it)
        doc = load_readable(self.documents, req.document_id, req.user_id)
        if not doc.can_share(req.user_id):
            # Checked before the email lookup, so a viewer cannot probe which emails are registered
            raise PermissionDenied()
        # Find the target user by email
        target = self.users.get_by_email(req.email) if req.email else None
        if target is None:
            raise NotFoundError("user not found")
        # Unknown text becomes None; Document rejects it with "access must be editor or viewer"
        level = AccessLevel(req.access) if req.access in {a.value for a in AccessLevel} else None
        # Apply the share, save, publish events, return the new list
        doc.share(req.user_id, str(target["id"]), level, self.clock())
        self.documents.save_collaborators(doc)
        self.dispatcher.publish(doc.pull_events(), doc)
        return collaborator_list(doc, self.users)


# Remove a collaborator's access
class RevokeAccess:
    def __init__(self, documents, dispatcher, clock):
        self.documents = documents
        self.dispatcher = dispatcher
        self.clock = clock

    def execute(self, req):
        # Load the document (404 if the user may not read it)
        doc = load_readable(self.documents, req.document_id, req.user_id)
        # No can_share check here: Document.revoke enforces it (only the owner)
        doc.revoke(req.user_id, req.target_user_id, self.clock())
        # Save, then publish the events
        self.documents.save_collaborators(doc)
        self.dispatcher.publish(doc.pull_events(), doc)
