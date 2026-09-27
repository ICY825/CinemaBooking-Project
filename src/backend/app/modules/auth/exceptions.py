"""Lỗi nghiệp vụ riêng của module auth."""

from __future__ import annotations

from app.middleware.error_handler import AppError


def invalid_credentials() -> AppError:
    # Cùng thông báo cho "sai email" và "sai mật khẩu" để không dò được tài khoản.
    return AppError("UNAUTHENTICATED", "Email hoặc mật khẩu không đúng.", status_code=401)


def account_locked() -> AppError:
    return AppError("ACCOUNT_LOCKED", "Tài khoản đã bị khoá.", status_code=403)


def reset_token_invalid() -> AppError:
    return AppError(
        "RESET_TOKEN_INVALID",
        "Liên kết đặt lại mật khẩu không hợp lệ hoặc đã hết hạn.",
        status_code=422,
    )
