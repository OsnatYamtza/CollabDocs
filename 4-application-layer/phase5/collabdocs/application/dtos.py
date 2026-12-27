"""Request and response DTOs: plain values that cross the API boundary.

A request DTO's parse() is the only place that raises ValidationError
(invalid_input). It keeps exactly the Phase 4 checks and messages.
"""
from dataclasses import dataclass
from datetime import datetime

from ..errors import ValidationError


# Build a ValidationError for one field
def _invalid(field, message):
    return ValidationError(message, fields={field: message})


# Read the email from the body, trimmed and lowercased
def _email(body):
    return str(body.get("email", "")).strip().lower()


# --- Request DTOs ---
# frozen=True: a request cannot be changed after it is built, so a use case
# sees exactly what parse() checked. The user id always comes from the token
# (passed in by the route handler), never from the request body.

# Registration input: email and password
@dataclass(frozen=True)
class RegisterRequest:
    email: str
    password: str

    # Check the email and password and build the request
    @classmethod
    def parse(cls, body):
        body = body or {}
        email, password = _email(body), str(body.get("password", ""))
        if "@" not in email:
            raise _invalid("email", "a valid email is required")
        if len(password) < 8:
            raise _invalid("password", "password must be at least 8 characters")
        return cls(email, password)


# Login input: email and password
@dataclass(frozen=True)
class LoginRequest:
    email: str
    password: str

    @classmethod
    def parse(cls, body):
        # No format checks on login: a wrong email or password gets the same
        # "invalid email or password" from AuthService
        body = body or {}
        return cls(_email(body), str(body.get("password", "")))


# List the user's documents
@dataclass(frozen=True)
class ListDocumentsRequest:
    user_id: str


# Create a document: owner and title
@dataclass(frozen=True)
class CreateDocumentRequest:
    user_id: str
    title: str

    @classmethod
    def parse(cls, user_id, body):
        # The title rules (required, length) are enforced by Document
        return cls(user_id, str((body or {}).get("title", "")))


# Get one document
@dataclass(frozen=True)
class GetDocumentRequest:
    user_id: str
    document_id: str


# Save new content on top of base_version
@dataclass(frozen=True)
class EditDocumentRequest:
    user_id: str
    document_id: str
    content: str
    base_version: int

    # Check that content and version are present and valid
    @classmethod
    def parse(cls, user_id, document_id, body):
        body = body or {}
        if "content" not in body:
            raise _invalid("content", "content is required")
        version = body.get("version")
        # bool is a subclass of int in Python, so reject it explicitly
        if not isinstance(version, int) or isinstance(version, bool):
            raise _invalid("version", "version must be an integer")
        return cls(user_id, document_id, str(body["content"]), version)


# Join a document's real-time room
@dataclass(frozen=True)
class JoinDocumentRequest:
    user_id: str
    document_id: str


# List a document's collaborators
@dataclass(frozen=True)
class ListCollaboratorsRequest:
    user_id: str
    document_id: str


# Share a document with a user found by email
@dataclass(frozen=True)
class ShareDocumentRequest:
    user_id: str
    document_id: str
    email: str
    access: str

    @classmethod
    def parse(cls, user_id, document_id, body):
        body = body or {}
        # A bad access value is rejected by Document ("access must be editor or viewer")
        return cls(user_id, document_id, _email(body), str(body.get("access", "")))


# Remove a collaborator's access
@dataclass(frozen=True)
class RevokeAccessRequest:
    user_id: str
    document_id: str
    target_user_id: str


# List a document's versions
@dataclass(frozen=True)
class ListVersionsRequest:
    user_id: str
    document_id: str


# Get one version by number
@dataclass(frozen=True)
class GetVersionRequest:
    user_id: str
    document_id: str
    number: str  # raw URL text; a non-number is "version not found"


# Restore an earlier version by number
@dataclass(frozen=True)
class RestoreVersionRequest:
    user_id: str
    document_id: str
    number: str


# --- Response DTOs ---
# Plain values, one shape per view (ADR 0011). No domain object leaves the
# application layer. Field names here are Python style; presenters.py turns
# them into the API's camelCase.

# For the document list: no content, so the list stays small (performance is ranked first)
@dataclass(frozen=True)
class DocumentSummary:
    id: str
    title: str
    updated_at: datetime
    access: str


# One full document, with content
@dataclass(frozen=True)
class DocumentDetails:
    id: str
    title: str
    content: str
    version: int
    created_at: datetime
    updated_at: datetime
    access: str | None = None  # None for broadcasts and conflicts (not for one user)


# A user shown by id and email
@dataclass(frozen=True)
class Person:
    user_id: str
    email: str | None


# One collaborator and their access level
@dataclass(frozen=True)
class CollaboratorEntry:
    user_id: str
    email: str | None
    access: str


# The owner plus all collaborators
@dataclass(frozen=True)
class CollaboratorList:
    owner: Person
    collaborators: tuple[CollaboratorEntry, ...]


# One row in the version history (no content)
@dataclass(frozen=True)
class VersionSummary:
    number: int
    saved_by: Person
    saved_at: datetime
    restored_from: int | None


# One full version, with content
@dataclass(frozen=True)
class VersionDetails:
    number: int
    title: str
    content: str
    saved_by: Person
    saved_at: datetime
    restored_from: int | None
