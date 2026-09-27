"""Factory tạo `AppError` với mã lỗi chuẩn của SPEC mục 3.2.

Lỗi validate schema thông thường đi qua `validation_error_handler` (RequestValidationError);
các hàm ở đây dùng cho kiểm tra mức nghiệp vụ. Lỗi riêng của một module (ví dụ
`ACCOUNT_LOCKED`) nằm trong `app/modules/<module>/exceptions.py`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.middleware.error_handler import AppError


def unauthenticated(message: str = "Phiên đăng nhập không hợp lệ, vui lòng đăng nhập.") -> AppError:
    return AppError(
        "UNAUTHENTICATED", message, status_code=401, headers={"WWW-Authenticate": "Bearer"}
    )


def token_expired() -> AppError:
    return AppError(
        "TOKEN_EXPIRED",
        "Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.",
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def permission_denied() -> AppError:
    return AppError(
        "PERMISSION_DENIED", "Bạn không có quyền thực hiện thao tác này.", status_code=403
    )


def resource_not_found(entity: str = "Dữ liệu") -> AppError:
    return AppError("RESOURCE_NOT_FOUND", f"{entity} không tồn tại.", status_code=404)


def version_conflict(field: str = "row_version") -> AppError:
    return AppError(
        "VERSION_CONFLICT",
        "Dữ liệu đã bị người khác thay đổi, vui lòng tải lại.",
        status_code=409,
        details={"field": field},
    )


def duplicate_resource(field: str, message: str = "Dữ liệu đã tồn tại.") -> AppError:
    return AppError("DUPLICATE_RESOURCE", message, status_code=409, details={"field": field})


def invalid_state(message: str) -> AppError:
    return AppError("INVALID_STATE", message, status_code=409)


def validation_error(
    message: str = "Dữ liệu đầu vào không hợp lệ.",
    details: Mapping[str, Any] | list[Any] | None = None,
) -> AppError:
    return AppError("VALIDATION_ERROR", message, status_code=422, details=details)
