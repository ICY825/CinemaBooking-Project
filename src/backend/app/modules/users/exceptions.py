"""Lỗi nghiệp vụ riêng của module users."""

from __future__ import annotations

from app.middleware.error_handler import AppError


def cinema_required() -> AppError:
    return AppError("CINEMA_REQUIRED", "Nhân viên phải thuộc một rạp.", status_code=422)


def self_lockout() -> AppError:
    return AppError(
        "SELF_LOCKOUT",
        "Không thể tự khoá hoặc tự hạ quyền tài khoản của mình.",
        status_code=400,
    )


def wrong_password() -> AppError:
    return AppError("WRONG_PASSWORD", "Mật khẩu hiện tại không đúng.", status_code=400)
