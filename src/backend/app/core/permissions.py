"""Quyền theo vai trò, thuần logic, không phụ thuộc FastAPI.

Quyền = quyền hành động (bảng dưới) + phạm vi bản ghi. Hàm ở đây chỉ trả lời "vai trò này
có quyền X không?"; phạm vi (ví dụ nhân viên chỉ thao tác trên rạp của mình, PRD BR5) được
kiểm riêng trong `permissions.py` của module sở hữu dữ liệu.
"""

from __future__ import annotations

from app.common.enums import UserRole
from app.core.constants import PermissionCode


ROLE_PERMISSIONS: dict[UserRole, frozenset[str]] = {
    UserRole.ADMIN: frozenset(
        {
            PermissionCode.USER_MANAGE,
            PermissionCode.AUDIT_READ,
            PermissionCode.CATALOG_MANAGE,
            PermissionCode.SHOWTIME_MANAGE,
            PermissionCode.PROMOTION_MANAGE,
            PermissionCode.POS_SELL,
            PermissionCode.TICKET_CHECKIN,
            PermissionCode.REPORT_READ,
        }
    ),
    UserRole.STAFF: frozenset({PermissionCode.POS_SELL, PermissionCode.TICKET_CHECKIN}),
    UserRole.CUSTOMER: frozenset(),
}


def role_has_permission(role: str, code: str) -> bool:
    try:
        return code in ROLE_PERMISSIONS[UserRole(role)]
    except ValueError:
        return False
