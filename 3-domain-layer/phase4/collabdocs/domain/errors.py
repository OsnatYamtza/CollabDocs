"""Domain errors: a business rule was broken. The middleware maps them to HTTP."""


class DomainError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


class InvalidTitle(DomainError):
    pass


class InvalidContent(DomainError):
    pass


class PermissionDenied(DomainError):
    def __init__(self, message="you do not have permission to do this"):
        super().__init__(message)


class VersionConflict(DomainError):
    def __init__(self, message="document was changed by someone else"):
        super().__init__(message)


class InvalidShare(DomainError):
    pass


class CollaboratorNotFound(DomainError):
    def __init__(self, message="collaborator not found"):
        super().__init__(message)


class VersionNotFound(DomainError):
    def __init__(self, message="version not found"):
        super().__init__(message)
