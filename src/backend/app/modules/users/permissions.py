"""Kiểm tra phạm vi cho thao tác quản lý tài khoản (quyền hành động `user.manage` đã được
`require_permission` kiểm ở router)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.common.enums import UserRole
from app.modules.users.exceptions import self_lockout
from app.modules.users.repository import UserRow


def ensure_not_self_lockout(actor: UserRow, target_id: int, changes: Mapping[str, Any]) -> None:
    """PRD F1.5: admin không tự khoá hay tự hạ quyền, để hệ thống luôn còn người quản trị."""
    if actor.id != target_id:
        return
    demoted = changes.get("role", UserRole.ADMIN) != UserRole.ADMIN
    if changes.get("is_active") is False or demoted:
        raise self_lockout()
