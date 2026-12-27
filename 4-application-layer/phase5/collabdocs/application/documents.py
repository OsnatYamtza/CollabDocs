"""Use cases on a single document: list, create, get, edit, join."""
import uuid

from ..domain.document import Document
from ..domain.errors import VersionConflict
from ..errors import ConflictError, NotFoundError
from .mappers import document_details, document_summary


# True if the value is a valid UUID string
def is_uuid(value):
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def load_readable(documents, document_id, user_id):
    """The document if this user may read it. Otherwise 404, so another user's
    document looks exactly like a missing one."""
    # A malformed id is answered as "not found" here; passed to PostgreSQL it would raise (500)
    doc = documents.get(document_id) if is_uuid(document_id) else None
    if doc is None or not doc.can_read(user_id):
        raise NotFoundError("document not found")
    return doc


def conflict(documents, document_id, user_id):
    """Someone saved first: raise 409 with the current document."""
    current = load_readable(documents, document_id, user_id)
    return ConflictError("document was changed by someone else", current=document_details(current))


# Return summaries of every document this user can see
class ListDocuments:
    def __init__(self, documents):
        self.documents = documents

    def execute(self, req):
        return [document_summary(row) for row in self.documents.list_for_user(req.user_id)]


# Create a new document owned by the requesting user
class CreateDocument:
    def __init__(self, documents, dispatcher, clock, new_id):
        self.documents = documents
        self.dispatcher = dispatcher
        self.clock = clock
        self.new_id = new_id

    def execute(self, req):
        # Build the document and its first version, then save both
        doc, first_version = Document.create(self.new_id(), req.user_id, req.title, self.clock())
        self.documents.add(doc, first_version)
        # Publish only after the save: if add() fails, no event goes out
        self.dispatcher.publish(doc.pull_events(), doc)
        # Return the new document with the user's access level
        return document_details(doc, req.user_id)


# Return one document the user may read
class GetDocument:
    def __init__(self, documents):
        self.documents = documents

    def execute(self, req):
        return document_details(load_readable(self.documents, req.document_id, req.user_id), req.user_id)


# Save new content, with optimistic locking
class EditDocument:
    def __init__(self, documents, dispatcher, clock):
        self.documents = documents
        self.dispatcher = dispatcher
        self.clock = clock

    def execute(self, req):
        # Load the document (404 if the user may not read it)
        doc = load_readable(self.documents, req.document_id, req.user_id)
        # A conflict can come from two places, and both end in the same 409:
        # the domain (the browser's version is old) or the database (another
        # instance saved after we loaded the document)
        try:
            new_version = doc.edit(req.user_id, req.content, req.base_version, self.clock())
            saved = self.documents.save_content(doc, new_version, req.base_version)
        except VersionConflict:
            saved = False
        if not saved:
            # Seen by the domain, or by the database at the same moment
            raise conflict(self.documents, req.document_id, req.user_id)
        # Publish events after the successful save and return the result
        self.dispatcher.publish(doc.pull_events(), doc)
        return document_details(doc, req.user_id)


class JoinDocument:
    """Anyone who may read a document may join its real-time room."""

    def __init__(self, documents):
        self.documents = documents

    def execute(self, req):
        # A malformed id cannot match any document
        if not is_uuid(req.document_id):
            return False
        # Allowed only if the document exists and the user may read it
        doc = self.documents.get(req.document_id)
        return doc is not None and doc.can_read(req.user_id)
