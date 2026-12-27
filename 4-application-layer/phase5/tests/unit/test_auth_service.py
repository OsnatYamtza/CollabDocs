from datetime import datetime, timedelta, timezone

import jwt
import pytest

from collabdocs.infrastructure.auth_service import AuthService
from collabdocs.errors import AuthenticationError, ConflictError
from collabdocs.infrastructure.memory_repositories import MemoryUserRepository

SECRET = "unit-test-secret"


@pytest.fixture
def auth():
    return AuthService(MemoryUserRepository(), SECRET, bcrypt_rounds=4)


def test_register_returns_user_and_valid_token(auth):
    user, token = auth.register("a@example.com", "password123")
    assert user["email"] == "a@example.com"
    assert auth.verify_token(token) == user["id"]


def test_password_is_stored_hashed(auth):
    auth.register("a@example.com", "password123")
    stored = auth.users.get_by_email("a@example.com")["password_hash"]
    assert stored != "password123"
    assert stored.startswith("$2")


def test_login_with_correct_password(auth):
    registered, _ = auth.register("a@example.com", "password123")
    user, token = auth.login("a@example.com", "password123")
    assert user["id"] == registered["id"]
    assert auth.verify_token(token) == registered["id"]


def test_wrong_password_and_unknown_email_give_the_same_error(auth):
    auth.register("a@example.com", "password123")
    with pytest.raises(AuthenticationError) as wrong:
        auth.login("a@example.com", "wrong-password")
    with pytest.raises(AuthenticationError) as unknown:
        auth.login("nobody@example.com", "password123")
    assert wrong.value.message == unknown.value.message == "invalid email or password"


def test_duplicate_email_raises_conflict(auth):
    auth.register("a@example.com", "password123")
    with pytest.raises(ConflictError) as error:
        auth.register("a@example.com", "password456")
    assert error.value.message == "email already registered"


def test_expired_tampered_and_garbage_tokens_are_rejected(auth):
    user, token = auth.register("a@example.com", "password123")
    expired = jwt.encode(
        {"sub": user["id"], "exp": datetime.now(timezone.utc) - timedelta(seconds=1)}, SECRET, algorithm="HS256"
    )
    wrong_secret = jwt.encode({"sub": user["id"]}, "another-secret", algorithm="HS256")
    assert auth.verify_token(expired) is None
    assert auth.verify_token(wrong_secret) is None
    assert auth.verify_token(token[:-2] + "xx") is None
    assert auth.verify_token("not-a-jwt") is None
    assert auth.verify_token("") is None
