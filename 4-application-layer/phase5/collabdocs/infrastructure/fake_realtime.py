"""Fake real-time service for unit tests: records broadcasts instead of sending them."""


class FakeRealtime:
    def __init__(self):
        # Every document that would have been broadcast
        self.broadcasts = []

    # Nothing to connect in tests
    def attach(self, app, verify_token, can_join):
        pass

    # Records the document instead of sending it
    def broadcast_document(self, doc):
        self.broadcasts.append(doc)
