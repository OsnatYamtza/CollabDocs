"""Error types raised by route handlers and adapters.

The middleware maps each one to an HTTP response in one place.
"""


class AppError(Exception):
    status = 500

    def __init__(self, message):
        super().__init__(message)
        self.message = message

    def body(self):
        return {"error": self.message}


class ValidationError(AppError):
    status = 400


class AuthenticationError(AppError):
    status = 401


class NotFoundError(AppError):
    status = 404


class ConflictError(AppError):
    status = 409

    def __init__(self, message, current=None):
        super().__init__(message)
        self.current = current

    def body(self):
        body = {"error": self.message}
        if self.current is not None:
            body["current"] = self.current
        return body


class ServiceUnavailableError(AppError):
    status = 503

    def __init__(self, message="database unavailable"):
        super().__init__(message)
