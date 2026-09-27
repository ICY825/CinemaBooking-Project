"""Logging có cấu trúc và che dữ liệu nhạy cảm.

Đây là lớp phòng thủ thứ hai: code không nên log mật khẩu/token ngay từ đầu, nhưng `redact`
vẫn che các key nhạy cảm nếu chúng lọt vào `before/after` của audit hay `extra=` của log.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from app.middleware.request_id import get_request_id


SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "new_password",
        "current_password",
        "token",
        "access_token",
        "refresh_token",
        "token_version",
        "secret",
    }
)
_MASK = "***"


def redact(data: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Che giá trị của key nhạy cảm, đệ quy vào dict/list con."""
    if data is None:
        return None
    result: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in SENSITIVE_KEYS:
            result[key] = _MASK
        elif isinstance(value, Mapping):
            result[key] = redact(value)
        elif isinstance(value, list):
            result[key] = [redact(item) if isinstance(item, Mapping) else item for item in value]
        else:
            result[key] = value
    return result


class SensitiveDataFilter(logging.Filter):
    """Che field nhạy cảm trong `record.__dict__` (structured `extra=`)."""

    def filter(self, record: logging.LogRecord) -> bool:
        for key in SENSITIVE_KEYS:
            if hasattr(record, key):
                setattr(record, key, _MASK)
        return True


class _RequestIdDefault(logging.Filter):
    """Điền `request_id` cho dòng log ngoài request (khởi động, seed) để formatter không lỗi."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = get_request_id() or "-"
        return True


def configure_logging(level: str = "INFO") -> None:
    """Cấu hình root logger một lần khi ứng dụng khởi động."""
    root = logging.getLogger()
    if root.handlers:
        return
    handler = logging.StreamHandler()
    handler.addFilter(SensitiveDataFilter())
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
    )
    handler.addFilter(_RequestIdDefault())
    root.addHandler(handler)
    root.setLevel(level)
