"""Use case đăng ký, đăng nhập, làm mới token, đăng xuất, quên/đặt lại mật khẩu (PRD F1.1–F1.3).

Module auth không sở hữu bảng nào: SQL trên `users` đi qua `users/repository.py`.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import BackgroundTasks
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.enums import UserRole
from app.core.config import settings
from app.core.exceptions import duplicate_resource, token_expired, unauthenticated
from app.core.security import (
    TokenError,
    TokenExpiredError,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.integrations.email.service import send_email
from app.modules.audit_logs.service import record_audit
from app.modules.auth.exceptions import account_locked, invalid_credentials, reset_token_invalid
from app.modules.auth.schemas import RegisterRequest, TokenPair
from app.modules.users import repository as users_repository
from app.modules.users.repository import UserRow


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def issue_tokens(user: UserRow) -> TokenPair:
    access = timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    refresh = timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    return TokenPair(
        access_token=create_token(user.id, "access", user.token_version, access),
        refresh_token=create_token(user.id, "refresh", user.token_version, refresh),
        expires_in=int(access.total_seconds()),
    )


def register(db: Session, body: RegisterRequest) -> UserRow:
    email = _normalize_email(body.email)
    if users_repository.email_exists(db, email):
        raise duplicate_resource("email", "Email đã được sử dụng.")
    try:
        user = users_repository.create(
            db,
            email=email,
            password_hash=hash_password(body.password),
            full_name=body.full_name,
            phone=body.phone,
            role=UserRole.CUSTOMER.value,
        )
    except IntegrityError as exc:
        db.rollback()
        raise duplicate_resource("email", "Email đã được sử dụng.") from exc
    db.commit()
    return user


def login(db: Session, *, email: str, password: str) -> TokenPair:
    user = users_repository.get_by_email(db, _normalize_email(email))
    # Luôn gọi verify_password (với hash giả nếu không có user) để thời gian phản hồi như nhau.
    password_ok = verify_password(password, user.password_hash if user else None)
    if user is None or not password_ok:
        raise invalid_credentials()
    if not user.is_active:
        raise account_locked()
    return issue_tokens(user)


def refresh(db: Session, refresh_token: str) -> TokenPair:
    try:
        payload = decode_token(refresh_token, "refresh")
    except TokenExpiredError as exc:
        raise token_expired() from exc
    except TokenError as exc:
        raise unauthenticated() from exc
    user = users_repository.get_by_id(db, payload.sub)
    if user is None or not user.is_active or user.token_version != payload.token_version:
        raise token_expired()
    return issue_tokens(user)


def logout(db: Session, user: UserRow) -> None:
    """Thu hồi mọi access/refresh token của tài khoản trên mọi thiết bị."""
    users_repository.revoke_tokens(db, user.id)
    db.commit()


def request_password_reset(db: Session, *, email: str, background: BackgroundTasks) -> None:
    # Trả cùng một kết quả dù email có tồn tại hay không, để không dò được tài khoản.
    user = users_repository.get_by_email(db, _normalize_email(email))
    if user is None or not user.is_active:
        return
    minutes = settings.RESET_TOKEN_EXPIRE_MINUTES
    token = create_token(user.id, "reset", user.token_version, timedelta(minutes=minutes))
    link = f"{settings.PUBLIC_APP_URL}/#!/reset-password?token={token}"
    background.add_task(
        send_email,
        user.email,
        "Đặt lại mật khẩu - Cinema Booking",
        f"Chào {user.full_name},\n\nMở liên kết sau để đặt lại mật khẩu "
        f"(hiệu lực {minutes} phút):\n{link}\n\n"
        "Nếu bạn không yêu cầu, hãy bỏ qua email này.",
    )


def confirm_password_reset(db: Session, *, token: str, new_password: str, ip: str | None) -> None:
    try:
        payload = decode_token(token, "reset")
    except TokenError as exc:
        raise reset_token_invalid() from exc
    user = users_repository.get_by_id(db, payload.sub)
    # token_version tăng ngay dưới đây, nên mỗi liên kết chỉ dùng được một lần.
    if user is None or not user.is_active or user.token_version != payload.token_version:
        raise reset_token_invalid()
    users_repository.set_password_and_revoke(db, user.id, hash_password(new_password))
    record_audit(
        db,
        actor_id=user.id,
        action="user.reset_password",
        entity_type="users",
        entity_id=user.id,
        ip=ip,
    )
    db.commit()
