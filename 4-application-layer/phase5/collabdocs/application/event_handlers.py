"""Side effects driven by domain events (FR5)."""
import json
import sys
from dataclasses import asdict
from enum import Enum

from ..domain.events import AccessRevoked, DocumentCreated, DocumentEdited, DocumentShared, VersionRestored
from .mappers import document_details

# Every event gets an audit line; only events that change the content are broadcast,
# because viewers need to see new text, not who was shared with
ALL_EVENTS = (DocumentCreated, DocumentEdited, DocumentShared, AccessRevoked, VersionRestored)
CONTENT_EVENTS = (DocumentEdited, VersionRestored)


def broadcast_handler(realtime, present):
    """Tells every session viewing the document about the new content.

    present turns the DocumentDetails DTO into the wire shape; it is passed in
    by create_app, so this layer does not depend on the presentation code.
    """
    def broadcast_document(event, document):
        # Broadcasts go to every viewer, so they carry no access level.
        # The document after the save is passed in, so no extra database read is needed
        realtime.broadcast_document(present(document_details(document)))
    return broadcast_document


# Turn enums and datetimes into JSON-friendly values
def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
    return value


def audit_handler(event, document):
    """One JSON line per business action: who did what and when."""
    # Written to stdout like every other log line, so it is not durable:
    # the log is the only record of sharing and revoking (see phase6-analysis.md)
    fields = {key: _plain(value) for key, value in asdict(event).items()}
    line = {"time": fields.pop("occurred_at"), "level": "info", "type": "audit", "event": type(event).__name__}
    line.update(fields)
    # Write the line and flush right away
    sys.stdout.write(json.dumps(line) + "\n")
    sys.stdout.flush()


def subscribe_all(dispatcher, realtime, present):
    """Registers every side effect. Called once, from create_app."""
    # Broadcast content changes; audit every event
    broadcast = broadcast_handler(realtime, present)
    for event_type in CONTENT_EVENTS:
        dispatcher.subscribe(event_type, broadcast)
    for event_type in ALL_EVENTS:
        dispatcher.subscribe(event_type, audit_handler)
