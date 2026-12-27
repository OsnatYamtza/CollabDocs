"""Use cases on a document's version history: list, get, restore."""
from ..errors import NotFoundError
from .documents import conflict, load_readable
from .mappers import document_details, emails_of, version_details, version_summary


# Load a version by number; 404 if missing or not a number
def load_version(documents, doc, number):
    old = documents.get_version(doc.id, int(number)) if str(number).isdigit() else None
    if old is None:
        raise NotFoundError("version not found")
    return old


# Return a document's version history
class ListVersions:
    def __init__(self, documents, users):
        self.documents = documents
        self.users = users

    def execute(self, req):
        # Load the document, its versions and the savers' emails
        doc = load_readable(self.documents, req.document_id, req.user_id)
        versions = self.documents.list_versions(doc.id)
        emails = emails_of(self.users, (v.saved_by for v in versions))
        return [version_summary(v, emails) for v in versions]


# Return one version with its content
class GetVersion:
    def __init__(self, documents, users):
        self.documents = documents
        self.users = users

    def execute(self, req):
        doc = load_readable(self.documents, req.document_id, req.user_id)
        old = load_version(self.documents, doc, req.number)
        return version_details(old, emails_of(self.users, [old.saved_by]))


# Bring back an earlier version as a new one
class RestoreVersion:
    def __init__(self, documents, dispatcher, clock):
        self.documents = documents
        self.dispatcher = dispatcher
        self.clock = clock

    def execute(self, req):
        # Load the document and the version to restore
        doc = load_readable(self.documents, req.document_id, req.user_id)
        old = load_version(self.documents, doc, req.number)
        # Remember the current version for the database check, then restore
        expected = doc.version
        new_version = doc.restore(req.user_id, old, self.clock())
        if not self.documents.save_content(doc, new_version, expected):
            # A save happened at the same moment
            raise conflict(self.documents, req.document_id, req.user_id)
        # Publish events and return the updated document
        self.dispatcher.publish(doc.pull_events(), doc)
        return document_details(doc, req.user_id)
