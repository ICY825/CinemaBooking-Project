"""Dependency FastAPI cho xác thực và phân quyền.

Phần cần `Depends`/`Request` nằm ở đây; logic thuần (JWT, bảng quyền theo vai trò) nằm ở
`app/core/security.py` và `app/core/permissions.py` để dùng lại được ngoài HTTP (test, script).
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import permission_denied, token_expired, unauthenticated
from app.core.permissions import role_has_permission
from app.core.security import TokenError, TokenExpiredError, decode_token
from app.modules.users import repository as users_repository
from app.modules.users.repository import UserRow


_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> UserRow:
    if credentials is None:
        raise unauthenticated("Vui lòng đăng nhập.")
    try:
        payload = decode_token(credentials.credentials, "access")
    except TokenExpiredError as exc:
        raise token_expired() from exc
    except TokenError as exc:
        raise unauthenticated() from exc

    user = users_repository.get_by_id(db, payload.sub)
    if user is None or not user.is_active:
        raise unauthenticated()
    if user.token_version != payload.token_version:
        # Phiên đã bị thu hồi (đăng xuất, đổi mật khẩu, khoá, đổi quyền): client làm mới token
        # hoặc đăng nhập lại, giống hệt token hết hạn.
        raise token_expired()

    request.state.user = user  # để AuditMiddleware ghi được actor_id
    return user


def require_permission(code: str) -> Callable[..., UserRow]:
    """Dependency factory cho endpoint gắn cứng một quyền hành động. Phạm vi bản ghi (ví dụ
    nhân viên chỉ thấy rạp của mình) do service/permissions của module kiểm tiếp."""

    def dependency(user: UserRow = Depends(get_current_user)) -> UserRow:
        if not role_has_permission(user.role, code):
            raise permission_denied()
        return user

    return dependency


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
