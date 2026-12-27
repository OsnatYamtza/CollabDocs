"""Storage interfaces. Pure CRUD: no permission checks and no validation.

DocumentRepository stores and returns domain objects (Document, Version);
UserRepository rows are plain dicts.
"""
from typing import Protocol

from ..domain.document import Document
from ..domain.version import Version


# Interface for storing documents and their versions
class DocumentRepository(Protocol):
    def list_for_user(self, user_id: str) -> list[dict]:
        """Documents the user owns or collaborates on: {id, title, updated_at, access},
        most recently updated first."""

    def get(self, doc_id: str) -> Document | None:
        """The document with its collaborators, or None."""

    def add(self, document: Document, first_version: Version) -> None:
        """Stores a new document and its first version."""

    def save_content(self, document: Document, version: Version, expected_version: int) -> bool:
        """In one transaction: updates the document only if the stored version equals
        expected_version, then stores the version. False (nothing written) otherwise."""

    def save_collaborators(self, document: Document) -> None:
        """Replaces the stored collaborators with the document's."""

    def list_versions(self, doc_id: str) -> list[Version]:
        """Newest first, without content (content is "")."""

    def get_version(self, doc_id: str, number: int) -> Version | None:
        """One version with its content, or None."""

    def ping(self) -> None:
        """Raises ServiceUnavailableError if storage is unreachable."""


# Interface for storing user accounts
class UserRepository(Protocol):
    def create(self, email: str, password_hash: str) -> dict | None:
        """Returns {id, email}, or None if the email is already registered."""

    def get_by_email(self, email: str) -> dict | None:
        """Returns {id, email, password_hash}, or None."""

    def get_by_id(self, user_id: str) -> dict | None:
        """Returns {id, email}, or None."""
