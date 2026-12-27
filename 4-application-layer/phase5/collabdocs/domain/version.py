"""A snapshot of a document at one save (immutable entity, identity = document id + number)."""
from dataclasses import dataclass
from datetime import datetime


# Fields of one saved version; never changed after it is created
@dataclass(frozen=True)
class Version:
    document_id: str
    number: int                       # the document's version number after that save
    title: str
    content: str
    saved_by: str                     # user id
    saved_at: datetime
    restored_from: int | None = None  # set only on a version created by restore
