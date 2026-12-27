"""Storage interfaces. Pure CRUD: no permission checks and no validation.

Rows are plain dicts with the database column names.
"""
from typing import Protocol


class DocumentRepository(Protocol):
    def list_by_owner(self, owner_id: str) -> list[dict]:
        """The owner's documents, most recently updated first."""

    def create(self, owner_id: str, title: str) -> dict:
        """Creates a document with empty content and version 1."""

    def get(self, doc_id: str, owner_id: str) -> dict | None:
        """The document if it exists and has this owner, else None."""

    def update_content(self, doc_id: str, owner_id: str, content: str, version: int) -> dict | None:
        """Saves only if the stored version equals `version`. Returns the new row, or None."""

    def ping(self) -> None:
        """Raises ServiceUnavailableError if storage is unreachable."""


class UserRepository(Protocol):
    def create(self, email: str, password_hash: str) -> dict | None:
        """Returns {id, email}, or None if the email is already registered."""

    def get_by_email(self, email: str) -> dict | None:
        """Returns {id, email, password_hash}, or None."""

    def get_by_id(self, user_id: str) -> dict | None:
        """Returns {id, email}, or None."""
