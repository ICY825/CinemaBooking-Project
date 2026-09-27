"""Băm mật khẩu và JWT (PRD F1.2–F1.4).

JWT mang `sub` (id người dùng), `type` (access/refresh/reset) và `ver` = `users.token_version`
lúc phát hành. Đăng xuất, đổi/đặt lại mật khẩu, khoá tài khoản hay đổi vai trò đều tăng
`token_version`, nên mọi token cũ bị từ chối ngay ở request kế tiếp.

File này không phụ thuộc FastAPI: lỗi token báo bằng exception nội bộ, tầng dependency
(`app/dependencies.py`) mới đổi sang lỗi HTTP.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

import bcrypt
import jwt

from app.core.config import settings


TokenType = Literal["access", "refresh", "reset"]

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_BYTES = 72  # giới hạn cứng của bcrypt

# Dùng khi email không tồn tại để đăng nhập tốn thời gian như nhau (không dò được tài khoản).
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt()).decode()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), (password_hash or _DUMMY_HASH).encode())
    except ValueError:  # hash hỏng hoặc mật khẩu quá 72 byte
        return False


@dataclass(frozen=True)
class TokenPayload:
    sub: int
    token_version: int


class TokenError(Exception):
    """Token không giải mã được, sai loại hoặc thiếu claim."""


class TokenExpiredError(TokenError):
    """Token đã hết hạn (`exp` ở quá khứ)."""


def create_token(
    user_id: int,
    token_type: TokenType,
    token_version: int,
    expires: timedelta,
    **claims: Any,
) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "ver": token_version,
        "iat": now,
        "exp": now + expires,
        "jti": uuid4().hex,
        **claims,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str, expected_type: TokenType) -> TokenPayload:
    try:
        claims = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("Token đã hết hạn") from exc
    except jwt.PyJWTError as exc:
        raise TokenError("Token không hợp lệ") from exc

    # Refresh/reset token không được dùng thay access token và ngược lại.
    if claims.get("type") != expected_type:
        raise TokenError("Sai loại token")
    try:
        return TokenPayload(sub=int(claims["sub"]), token_version=int(claims["ver"]))
    except (KeyError, ValueError, TypeError) as exc:
        raise TokenError("Token thiếu claim bắt buộc") from exc
