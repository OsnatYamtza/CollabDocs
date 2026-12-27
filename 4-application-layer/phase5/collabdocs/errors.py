"""Error types raised by use cases, services, and adapters.

They carry no HTTP status: the middleware maps each type to a status and
a code in one table (Phase 5, Decision 3).
"""


# Base class for all app errors; keeps the message for the error envelope
class AppError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


class ValidationError(AppError):
    """Input is missing or has the wrong type (invalid_input)."""

    def __init__(self, message, fields=None):
        super().__init__(message)
        self.fields = fields or {}


# Missing or invalid token, or wrong email or password
class AuthenticationError(AppError):
    pass


# The requested resource does not exist
class NotFoundError(AppError):
    pass


# A clash with stored data (stale version or taken email)
class ConflictError(AppError):
    def __init__(self, message, current=None):
        super().__init__(message)
        self.current = current  # DocumentDetails, or None


# The database cannot be reached
class ServiceUnavailableError(AppError):
    def __init__(self, message="database unavailable"):
        super().__init__(message)
