"""Băm mật khẩu và JWT: logic thuần, không cần DB."""

from __future__ import annotations

from datetime import timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.permissions import role_has_permission
from app.core.security import (
    TokenError,
    TokenExpiredError,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)


def test_password_hash_round_trip():
    hashed = hash_password("Secret123")
    assert hashed != "Secret123"
    assert verify_password("Secret123", hashed)
    assert not verify_password("secret123", hashed)
    # Không có user: vẫn so với hash giả để thời gian như nhau, và luôn sai.
    assert not verify_password("Secret123", None)
    assert not verify_password("Secret123", "not-a-bcrypt-hash")


def test_token_round_trip_keeps_claims():
    token = create_token(7, "access", 3, timedelta(minutes=5))
    payload = decode_token(token, "access")
    assert payload.sub == 7
    assert payload.token_version == 3
    # Không nhúng vai trò: quyền luôn đọc lại từ DB ở mỗi request.
    assert "role" not in jwt.decode(token, options={"verify_signature": False})


def test_token_of_another_type_is_rejected():
    refresh = create_token(1, "refresh", 0, timedelta(minutes=5))
    with pytest.raises(TokenError):
        decode_token(refresh, "access")


def test_expired_token_raises_its_own_error():
    token = create_token(1, "access", 0, timedelta(seconds=-1))
    with pytest.raises(TokenExpiredError):
        decode_token(token, "access")


def test_token_signed_with_another_secret_is_rejected():
    forged = jwt.encode(
        {"sub": "1", "type": "access", "ver": 0},
        "another-secret-that-is-long-enough-for-hs256",
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(TokenError):
        decode_token(forged, "access")


def test_role_permissions():
    assert role_has_permission("admin", "user.manage")
    assert role_has_permission("admin", "audit.read")
    assert not role_has_permission("staff", "user.manage")
    assert role_has_permission("staff", "ticket.checkin")
    assert not role_has_permission("customer", "ticket.checkin")
    assert not role_has_permission("unknown-role", "user.manage")
