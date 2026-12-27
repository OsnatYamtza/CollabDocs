"""A user the owner has added to a document (value object)."""
from dataclasses import dataclass

from .access_level import AccessLevel


# Immutable pair: which user, at which level
@dataclass(frozen=True)
class Collaborator:
    user_id: str
    level: AccessLevel   # EDITOR or VIEWER only; changing the level replaces the collaborator
