"""Domain object -> response DTO. The only code that knows both sides (NFR2)."""
from .dtos import (
    CollaboratorEntry,
    CollaboratorList,
    DocumentDetails,
    DocumentSummary,
    Person,
    VersionDetails,
    VersionSummary,
)


def document_details(doc, user_id=None):
    """With user_id, includes that user's access level."""
    return DocumentDetails(
        id=doc.id,
        title=doc.title,
        content=doc.content,
        version=doc.version,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        access=doc.level_of(user_id).value if user_id is not None else None,
    )


# Takes a plain row, not a Document: list_for_user is a summary query and loads no aggregate
def document_summary(row):
    return DocumentSummary(id=str(row["id"]), title=row["title"], updated_at=row["updated_at"], access=row["access"])


# Review point: one database query per user. Fine for a few collaborators;
# a document with many would need one query for all ids
def _email_of(users, user_id):
    user = users.get_by_id(user_id)
    return user["email"] if user else None


# Owner plus collaborators with their emails, sorted by email
def collaborator_list(doc, users):
    entries = [CollaboratorEntry(c.user_id, _email_of(users, c.user_id), c.level.value) for c in doc.collaborators]
    entries.sort(key=lambda c: c.email or "")
    return CollaboratorList(owner=Person(doc.owner_id, _email_of(users, doc.owner_id)), collaborators=tuple(entries))


# Map each user id to its email (None ids skipped)
def emails_of(users, user_ids):
    # set(): each user is looked up once even if they saved many versions
    return {user_id: _email_of(users, user_id) for user_id in set(user_ids) - {None}}


# One version history row, with the saver's email
def version_summary(v, emails):
    return VersionSummary(v.number, Person(v.saved_by, emails.get(v.saved_by)), v.saved_at, v.restored_from)


# One full version, with the saver's email
def version_details(v, emails):
    return VersionDetails(v.number, v.title, v.content, Person(v.saved_by, emails.get(v.saved_by)),
                          v.saved_at, v.restored_from)
