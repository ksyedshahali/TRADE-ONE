import os
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-unit-tests-32-bytes")

import jwt
import pytest
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException

from shared.security import (
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    verify_password,
)


def test_bcrypt_roundtrip():
    h = hash_password("StrongPass!2026")
    assert verify_password("StrongPass!2026", h) is True
    assert verify_password("WrongPass", h) is False


def test_jwt_create_and_decode():
    tok = create_access_token(user_id=42, username="trader1", role="user")
    decoded = decode_access_token(tok)
    assert decoded.user_id == 42
    assert decoded.username == "trader1"
    assert decoded.role == "user"


def test_expired_jwt_raises_401_not_500():
    expired = jwt.encode(
        {"uid": 1, "sub": "admin", "role": "admin", "exp": datetime.now(timezone.utc) - timedelta(seconds=10)},
        os.environ["JWT_SECRET_KEY"],
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc:
        decode_access_token(expired)
    assert exc.value.status_code == 401


def test_fernet_encryption_roundtrip():
    secret = "kite_live_access_token_xyz123"
    encrypted = encrypt_secret(secret)
    assert encrypted != secret
    assert decrypt_secret(encrypted) == secret
