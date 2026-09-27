"""Kiểu trường dùng lại giữa các schema request."""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import AfterValidator, Field

from app.core.security import PASSWORD_MAX_BYTES, PASSWORD_MIN_LENGTH


def _check_password(value: str) -> str:
    if len(value) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Mật khẩu phải có ít nhất {PASSWORD_MIN_LENGTH} ký tự")
    if len(value.encode()) > PASSWORD_MAX_BYTES:
        raise ValueError(f"Mật khẩu quá dài (tối đa {PASSWORD_MAX_BYTES} byte)")
    if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
        raise ValueError("Mật khẩu phải có cả chữ và số")
    return value


# PRD F1.1: ít nhất 8 ký tự, gồm cả chữ và số.
Password = Annotated[str, AfterValidator(_check_password)]
Phone = Annotated[str, Field(pattern=r"^\+?\d{9,15}$")]
