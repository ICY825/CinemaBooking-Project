"""Use case hồ sơ cá nhân và quản lý tài khoản (PRD F1.4–F1.6).

Service sở hữu transaction: gọi repository, ghi audit trong cùng transaction rồi mới commit.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.enums import UserRole
from app.common.schemas.pagination import Page
from app.common.utils import expect
from app.common.utils.pagination import PageParams
from app.core.exceptions import duplicate_resource, resource_not_found, version_conflict
from app.core.security import hash_password, verify_password
from app.modules.audit_logs.service import record_audit, snapshot
from app.modules.cinemas import service as cinemas_service
from app.modules.users import repository as users_repository
from app.modules.users.exceptions import cinema_required, wrong_password
from app.modules.users.permissions import ensure_not_self_lockout
from app.modules.users.repository import UserRow
from app.modules.users.schemas import UserAdminUpdate, UserCreate, UserOut


_NULLABLE_FIELDS = {"phone", "cinema_id"}


def to_view(user: UserRow) -> UserOut:
    return UserOut.model_validate(user, from_attributes=True)


def _sent_fields(body: BaseModel) -> dict[str, Any]:
    """Trường client thực sự gửi; `null` tường minh chỉ xoá được cột cho phép null."""
    return {
        key: value
        for key, value in body.model_dump(exclude_unset=True, exclude={"row_version"}).items()
        if value is not None or key in _NULLABLE_FIELDS
    }


def _check_staff_cinema(db: Session, role: str, cinema_id: int | None) -> None:
    if role == UserRole.STAFF and cinema_id is None:
        raise cinema_required()
    if cinema_id is not None and not cinemas_service.cinema_exists(db, cinema_id):
        raise resource_not_found("Rạp")


# ---- Tài khoản của tôi -----------------------------------------------------------------


def update_me(db: Session, *, user: UserRow, body: BaseModel, expected_row_version: int) -> UserOut:
    changes = _sent_fields(body)
    if not users_repository.update_fields(db, user.id, expected_row_version, **changes):
        db.rollback()
        raise version_conflict()
    db.commit()
    return to_view(expect(users_repository.get_by_id(db, user.id)))


def change_password(
    db: Session, *, user: UserRow, current_password: str, new_password: str, ip: str | None
) -> None:
    """Đăng xuất mọi phiên, kể cả phiên hiện tại: client phải đăng nhập lại."""
    if not verify_password(current_password, user.password_hash):
        raise wrong_password()
    users_repository.set_password_and_revoke(db, user.id, hash_password(new_password))
    record_audit(
        db,
        actor_id=user.id,
        action="user.change_password",
        entity_type="users",
        entity_id=user.id,
        ip=ip,
    )
    db.commit()


# ---- Admin: quản lý tài khoản ---------------------------------------------------------


def list_users(
    db: Session, *, page_params: PageParams, q: str | None, role: UserRole | None
) -> Page[UserOut]:
    items, total = users_repository.list_page(
        db, page_params, q=q, role=role.value if role else None
    )
    return Page(
        items=[to_view(item) for item in items],
        page=page_params.page,
        page_size=page_params.page_size,
        total=total,
    )


def get_user(db: Session, user_id: int) -> UserOut:
    user = users_repository.get_by_id(db, user_id)
    if user is None:
        raise resource_not_found("Tài khoản")
    return to_view(user)


def create_user(db: Session, *, actor: UserRow, body: UserCreate, ip: str | None) -> UserOut:
    email = body.email.strip().lower()
    if users_repository.email_exists(db, email):
        raise duplicate_resource("email", "Email đã được sử dụng.")
    _check_staff_cinema(db, body.role, body.cinema_id)
    try:
        user = users_repository.create(
            db,
            email=email,
            password_hash=hash_password(body.password),
            full_name=body.full_name,
            phone=body.phone,
            role=body.role.value,
            cinema_id=body.cinema_id,
        )
    except IntegrityError as exc:  # hai request tạo cùng email đồng thời
        db.rollback()
        raise duplicate_resource("email", "Email đã được sử dụng.") from exc
    record_audit(
        db,
        actor_id=actor.id,
        action="user.create",
        entity_type="users",
        entity_id=user.id,
        after=snapshot(user),
        ip=ip,
    )
    db.commit()
    return to_view(user)


def update_user(
    db: Session, *, actor: UserRow, user_id: int, body: UserAdminUpdate, ip: str | None
) -> UserOut:
    target = users_repository.get_by_id(db, user_id)
    if target is None:
        raise resource_not_found("Tài khoản")
    changes = _sent_fields(body)
    ensure_not_self_lockout(actor, user_id, changes)
    _check_staff_cinema(
        db, changes.get("role", target.role), changes.get("cinema_id", target.cinema_id)
    )
    if "role" in changes:
        changes["role"] = changes["role"].value

    # Đổi quyền hoặc khoá tài khoản thì phiên đang có phải đăng nhập lại.
    revoke = "role" in changes or changes.get("is_active") is False
    if not users_repository.update_fields(
        db, user_id, body.row_version, revoke_tokens=revoke, **changes
    ):
        db.rollback()
        raise version_conflict()

    updated = expect(users_repository.get_by_id(db, user_id))
    record_audit(
        db,
        actor_id=actor.id,
        action="user.update",
        entity_type="users",
        entity_id=user_id,
        before=snapshot(target),
        after=snapshot(updated),
        ip=ip,
    )
    db.commit()
    return to_view(updated)


# ---- Dùng bởi module bookings ----------------------------------------------------------


def add_loyalty_points(db: Session, user_id: int, points: int) -> None:
    """Điểm thành viên (PRD F7.2, task 6.3). Không commit."""
    if points:
        users_repository.add_loyalty_points(db, user_id, points)


def get_user_row(db: Session, user_id: int) -> UserRow | None:
    return users_repository.get_by_id(db, user_id)


def find_by_email(db: Session, email: str) -> UserRow | None:
    return users_repository.get_by_email(db, email.strip().lower())
