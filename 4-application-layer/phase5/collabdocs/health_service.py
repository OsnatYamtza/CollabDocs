"""Health check service: is the database reachable?"""
from .errors import ServiceUnavailableError


# Answers the health check by pinging the document repository
class HealthService:
    def __init__(self, documents):
        self.documents = documents

    def check(self):
        """True if the database answers, False if it is unreachable."""
        try:
            self.documents.ping()
            return True
        except ServiceUnavailableError:
            return False
