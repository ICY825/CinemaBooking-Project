"""HTTP↔schema mapping cho hồ sơ cá nhân (`/users/me`) và quản lý tài khoản (admin)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.common.enums import UserRole
from app.common.schemas.pagination import Page
from app.common.utils.pagination import PageParams, page_params
from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import client_ip, get_current_user, require_permission
from app.modules.users import service as users_service
from app.modules.users.repository import UserRow
from app.modules.users.schemas import (
    ChangePasswordRequest,
    ProfileUpdate,
    UserAdminUpdate,
    UserCreate,
    UserOut,
)


router = APIRouter(prefix="/users", tags=["users"])

_admin = require_permission(PermissionCode.USER_MANAGE)


# ---- Tài khoản của tôi -----------------------------------------------------------------


@router.get("/me", response_model=UserOut)
def get_me(user: UserRow = Depends(get_current_user)) -> UserOut:
    return users_service.to_view(user)


@router.patch("/me", response_model=UserOut)
def update_me(
    body: ProfileUpdate,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    return users_service.update_me(db, user=user, body=body, expected_row_version=body.row_version)


@router.post("/me/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Đăng xuất mọi phiên, kể cả phiên hiện tại: client phải đăng nhập lại."""
    users_service.change_password(
        db,
        user=user,
        current_password=body.current_password,
        new_password=body.new_password,
        ip=client_ip(request),
    )


# ---- Admin: quản lý tài khoản ---------------------------------------------------------


@router.get("", response_model=Page[UserOut], dependencies=[Depends(_admin)])
def list_users(
    q: str | None = Query(default=None, max_length=100),
    role: UserRole | None = None,
    pagination: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
) -> Page[UserOut]:
    return users_service.list_users(db, page_params=pagination, q=q, role=role)


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate,
    request: Request,
    actor: UserRow = Depends(_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    return users_service.create_user(db, actor=actor, body=body, ip=client_ip(request))


@router.get("/{user_id}", response_model=UserOut, dependencies=[Depends(_admin)])
def get_user(user_id: int, db: Session = Depends(get_db)) -> UserOut:
    return users_service.get_user(db, user_id)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: UserAdminUpdate,
    request: Request,
    actor: UserRow = Depends(_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    return users_service.update_user(
        db, actor=actor, user_id=user_id, body=body, ip=client_ip(request)
    )
