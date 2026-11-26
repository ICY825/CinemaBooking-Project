"""Kiểu trường dùng lại giữa các schema request."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field, PlainSerializer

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


# Tiền VND tính bằng Decimal (PRD BR7), trả ra JSON dạng số (`75000.0`) thay vì chuỗi
# `"75000.00"` mặc định của Pydantic, để client so sánh/cộng được ngay.
MoneyOut = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
# Tiền nhập vào: không âm, tối đa 2 chữ số thập phân, tối đa 10 triệu một vé.
MoneyIn = Annotated[Decimal, Field(ge=0, le=10_000_000, max_digits=12, decimal_places=2)]
