"""Real-time interface."""
from typing import Callable, Protocol


# Interface for pushing live document updates to viewers
class RealtimeService(Protocol):
    def attach(
        self,
        app,
        verify_token: Callable[[str], str | None],
        can_join: Callable[[str, str], bool],
    ) -> None:
        """Connects the service to the Flask app.

        verify_token(token) returns the user id or None; can_join(user_id, doc_id) says
        whether that user may join the document's room.
        """

    def broadcast_document(self, doc: dict) -> None:
        """Sends "document_updated" with the document to everyone viewing it."""
