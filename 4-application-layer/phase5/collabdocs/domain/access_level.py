"""What a user is allowed to do with a document."""
from enum import Enum


# The three access levels, stored as plain strings
class AccessLevel(str, Enum):
    OWNER = "owner"      # created the document; can do everything
    EDITOR = "editor"    # read, edit, restore
    VIEWER = "viewer"    # read only
