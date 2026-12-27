"""Event dispatcher: fans domain events out to subscribed handlers (Decision 4).

In-process and synchronous. Use cases publish only after a successful save.
A failing handler is logged and never fails the request.
"""
import json
import sys
from datetime import datetime, timezone


# Maps event types to handlers and calls them on publish
class EventDispatcher:
    def __init__(self):
        self._handlers = {}  # event type -> [handler]

    # Register a handler for one event type
    def subscribe(self, event_type, handler):
        self._handlers.setdefault(event_type, []).append(handler)

    # Call every handler subscribed to each event's type
    def publish(self, events, document):
        # Runs on the request thread: a slow handler slows the response.
        # Nothing is stored, so if the process dies here the side effects are lost (ADR 0012)
        for event in events:
            for handler in self._handlers.get(type(event), []):
                try:
                    handler(event, document)
                except Exception as e:  # the save already happened; log and go on
                    _log_failure(event, handler, e)


class RecordingDispatcher:
    """For use case tests: keeps (event, document) pairs and calls nothing."""

    def __init__(self):
        self.published = []

    # Record the pairs instead of calling handlers
    def publish(self, events, document):
        self.published.extend((event, document) for event in events)

    # Just the events, without the documents
    @property
    def events(self):
        return [event for event, _ in self.published]


# Write one JSON error line to stdout for a failed handler
def _log_failure(event, handler, error):
    line = {
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "level": "error",
        "type": "event_handler_failed",
        "event": type(event).__name__,
        "handler": getattr(handler, "__name__", repr(handler)),
        "error": f"{type(error).__name__}: {error}",
    }
    # Print it and flush right away
    sys.stdout.write(json.dumps(line) + "\n")
    sys.stdout.flush()
