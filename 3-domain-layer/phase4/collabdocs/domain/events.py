"""Domain events: material business actions. Recorded, not consumed yet (Phase 5)."""
from dataclasses import dataclass
from datetime import datetime

from .access_level import AccessLevel


@dataclass(frozen=True)
class DocumentCreated:
    document_id: str
    user_id: str
    occurred_at: datetime
    title: str


@dataclass(frozen=True)
class DocumentEdited:
    document_id: str
    user_id: str
    occurred_at: datetime
    version: int


@dataclass(frozen=True)
class DocumentShared:
    document_id: str
    user_id: str
    occurred_at: datetime
    target_user_id: str
    level: AccessLevel


@dataclass(frozen=True)
class AccessRevoked:
    document_id: str
    user_id: str
    occurred_at: datetime
    target_user_id: str


@dataclass(frozen=True)
class VersionRestored:
    document_id: str
    user_id: str
    occurred_at: datetime
    version: int
    restored_from: int
