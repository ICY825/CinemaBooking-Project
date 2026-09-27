"""Helper nhỏ dùng chung, không thuộc domain cụ thể nào."""

from __future__ import annotations

from typing import TypeVar


T = TypeVar("T")


def expect(value: T | None, message: str = "Bản ghi liên quan không tồn tại") -> T:
    """Thu hẹp `T | None` thành `T` khi service đã tự đảm bảo giá trị tồn tại (ví dụ đọc lại
    ngay sau khi UPDATE thành công). Raise thay vì `assert` vì `python -O` bỏ assert."""
    if value is None:
        raise RuntimeError(message)
    return value
