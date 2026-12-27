"""Domain errors: a business rule was broken. The middleware maps them to HTTP."""


# Base class for all business-rule errors; keeps the message
class DomainError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


# Missing or too long title
class InvalidTitle(DomainError):
    pass


# Content is not a string
class InvalidContent(DomainError):
    pass


# The user's access level does not allow this action
class PermissionDenied(DomainError):
    def __init__(self, message="you do not have permission to do this"):
        super().__init__(message)


# The edit was based on an old version
class VersionConflict(DomainError):
    def __init__(self, message="document was changed by someone else"):
        super().__init__(message)


# Bad share request (wrong level, or sharing with the owner)
class InvalidShare(DomainError):
    pass


# Revoking a user who is not a collaborator
class CollaboratorNotFound(DomainError):
    def __init__(self, message="collaborator not found"):
        super().__init__(message)


# The version does not belong to this document
class VersionNotFound(DomainError):
    def __init__(self, message="version not found"):
        super().__init__(message)
