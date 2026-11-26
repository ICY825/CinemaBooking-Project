"""Nội dung QR của vé (PRD F6.1, SPEC mục 8): `CB1.<code>.<chữ ký>`.

`code` là chuỗi ngẫu nhiên không đoán được (lưu `tickets.code`); chữ ký là 32 ký tự hex đầu của
`HMAC-SHA256(khoá, code)`, nên không tự tạo được QR hợp lệ cho một mã bịa ra. Khoá lấy từ
`TICKET_SIGNING_KEY`, để trống thì dẫn xuất từ `JWT_SECRET_KEY` (khác mục đích nên băm kèm nhãn).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from app.core.config import settings


PREFIX = "CB1"


def _key() -> bytes:
    if settings.TICKET_SIGNING_KEY:
        return settings.TICKET_SIGNING_KEY.encode()
    return hashlib.sha256(f"ticket-qr:{settings.JWT_SECRET_KEY}".encode()).digest()


def _signature(code: str) -> str:
    return hmac.new(_key(), code.encode(), hashlib.sha256).hexdigest()[:32]


def new_code() -> str:
    return secrets.token_urlsafe(16)


def qr_payload(code: str) -> str:
    return f"{PREFIX}.{code}.{_signature(code)}"


def parse_qr(payload: str) -> str | None:
    """Trả `code` nếu QR đúng định dạng và chữ ký; ngược lại None."""
    parts = payload.strip().split(".")
    if len(parts) != 3 or parts[0] != PREFIX or not parts[1]:
        return None
    return parts[1] if hmac.compare_digest(_signature(parts[1]), parts[2].lower()) else None
