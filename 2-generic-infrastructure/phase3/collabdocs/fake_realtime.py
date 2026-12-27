"""Fake real-time service for unit tests: records broadcasts instead of sending them."""


class FakeRealtime:
    def __init__(self):
        self.broadcasts = []

    def attach(self, app, verify_token, can_join):
        pass

    def broadcast_document(self, doc):
        self.broadcasts.append(doc)
