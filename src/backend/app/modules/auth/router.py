"""HTTP↔schema mapping cho auth. Nghiệp vụ nằm trong `service.py`."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies import client_ip, get_current_user
from app.modules.auth import service as auth_service
from app.modules.auth.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenPair,
)
from app.modules.users.repository import UserRow
from app.modules.users.schemas import UserOut
from app.modules.users.service import to_view


router = APIRouter(prefix="/auth", tags=["auth"])

_RESET_ACCEPTED_MESSAGE = "Nếu email tồn tại, hướng dẫn đặt lại mật khẩu đã được gửi."


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: Session = Depends(get_db)) -> UserOut:
    return to_view(auth_service.register(db, body))


@router.post("/login", response_model=TokenPair)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenPair:
    return auth_service.login(db, email=body.email, password=body.password)


@router.post("/refresh", response_model=TokenPair)
def refresh(body: RefreshRequest, db: Session = Depends(get_db)) -> TokenPair:
    return auth_service.refresh(db, body.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(user: UserRow = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    auth_service.logout(db, user)


@router.post(
    "/forgot-password", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED
)
def forgot_password(
    body: ForgotPasswordRequest, background: BackgroundTasks, db: Session = Depends(get_db)
) -> MessageResponse:
    auth_service.request_password_reset(db, email=body.email, background=background)
    return MessageResponse(message=_RESET_ACCEPTED_MESSAGE)


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    body: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)
) -> None:
    auth_service.confirm_password_reset(
        db, token=body.token, new_password=body.new_password, ip=client_ip(request)
    )
