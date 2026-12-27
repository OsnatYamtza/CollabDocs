"""Authentication facade: register, log in, verify a token.

The only file that imports bcrypt and jwt. Each operation combines hashing,
the user repository, and token signing behind one call.
"""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from .errors import AuthenticationError, ConflictError

TOKEN_LIFETIME = timedelta(hours=24)


class AuthService:
    def __init__(self, users, secret, bcrypt_rounds=9):
        self.users = users
        self.secret = secret
        self.bcrypt_rounds = bcrypt_rounds

    def register(self, email, password):
        """Returns (user, token). Raises ConflictError if the email is taken."""
        password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=self.bcrypt_rounds)).decode()
        user = self.users.create(email, password_hash)
        if user is None:
            raise ConflictError("email already registered")
        return user, self._make_token(user)

    def login(self, email, password):
        """Returns (user, token). Same error for unknown email and wrong password."""
        user = self.users.get_by_email(email)
        if user is None or not bcrypt.checkpw(password.encode(), user["password_hash"].encode()):
            raise AuthenticationError("invalid email or password")
        return user, self._make_token(user)

    def verify_token(self, token):
        """Returns the user id inside a valid token, or None."""
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"])
        except jwt.InvalidTokenError:  # also covers expired tokens
            return None
        return claims.get("sub")

    def _make_token(self, user):
        claims = {
            "sub": str(user["id"]),
            "email": user["email"],
            "exp": datetime.now(timezone.utc) + TOKEN_LIFETIME,
        }
        return jwt.encode(claims, self.secret, algorithm="HS256")
