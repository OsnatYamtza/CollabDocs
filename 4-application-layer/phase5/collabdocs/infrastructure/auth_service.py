"""Authentication facade: register, log in, verify a token.

The only file that imports bcrypt and jwt. Each operation combines hashing,
the user repository, and token signing behind one call.
"""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from ..errors import AuthenticationError, ConflictError

# Tokens cannot be revoked before they expire (stateless, ADR 0005); logout only
# deletes the token in the browser
TOKEN_LIFETIME = timedelta(hours=24)


class AuthService:
    # bcrypt cost 9 is about 30 ms per hash; cost 10 pushed login p95 to about 240 ms under load.
    # secret: HS256 uses one shared key, so every app instance must get the same one
    def __init__(self, users, secret, bcrypt_rounds=9):
        self.users = users
        self.secret = secret
        self.bcrypt_rounds = bcrypt_rounds

    def register(self, email, password):
        """Returns (user, token). Raises ConflictError if the email is taken."""
        # Hash the password with a fresh salt, then store the user
        password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=self.bcrypt_rounds)).decode()
        user = self.users.create(email, password_hash)
        if user is None:
            raise ConflictError("email already registered")
        return user, self._make_token(user)

    def login(self, email, password):
        """Returns (user, token). Same error for unknown email and wrong password."""
        user = self.users.get_by_email(email)
        # One message for both cases, so the response does not reveal which emails exist.
        # Review point: bcrypt runs only for a known email, so the response time still differs
        if user is None or not bcrypt.checkpw(password.encode(), user["password_hash"].encode()):
            raise AuthenticationError("invalid email or password")
        return user, self._make_token(user)

    def current_user(self, user_id):
        """The logged-in user. Raises AuthenticationError if they no longer exist."""
        user = self.users.get_by_id(user_id)
        if user is None:
            raise AuthenticationError("authentication required")
        return user

    def verify_token(self, token):
        """Returns the user id inside a valid token, or None."""
        try:
            # The allowed algorithm is fixed, so a token claiming "alg: none" is rejected
            claims = jwt.decode(token, self.secret, algorithms=["HS256"])
        except jwt.InvalidTokenError:  # also covers expired tokens
            return None
        return claims.get("sub")

    # Signs a 24-hour token holding the user id and email
    def _make_token(self, user):
        claims = {
            "sub": str(user["id"]),
            "email": user["email"],
            "exp": datetime.now(timezone.utc) + TOKEN_LIFETIME,
        }
        return jwt.encode(claims, self.secret, algorithm="HS256")
