"""Domain events: material business actions. Recorded, not consumed yet (Phase 5)."""
from dataclasses import dataclass
from datetime import datetime

from .access_level import AccessLevel


# A new document was created
@dataclass(frozen=True)
class DocumentCreated:
    document_id: str
    user_id: str
    occurred_at: datetime
    title: str


# The content was saved as a new version
@dataclass(frozen=True)
class DocumentEdited:
    document_id: str
    user_id: str
    occurred_at: datetime
    version: int


# A user was given access (or had their level changed)
@dataclass(frozen=True)
class DocumentShared:
    document_id: str
    user_id: str
    occurred_at: datetime
    target_user_id: str
    level: AccessLevel


# A collaborator's access was removed
@dataclass(frozen=True)
class AccessRevoked:
    document_id: str
    user_id: str
    occurred_at: datetime
    target_user_id: str


# An earlier version was restored as a new one
@dataclass(frozen=True)
class VersionRestored:
    document_id: str
    user_id: str
    occurred_at: datetime
    version: int
    restored_from: int
