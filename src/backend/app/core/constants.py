"""Mã quyền (permission) dùng trong `require_permission`.

Vai trò là giá trị cố định trong `users.role` (`UserRole`); vai trò nào có quyền nào do
`app/core/permissions.py::ROLE_PERMISSIONS` quyết định. Các class dưới đây chỉ là hằng
chuỗi để tránh gõ nhầm.
"""

from __future__ import annotations


class PermissionCode:
    USER_MANAGE = "user.manage"
    AUDIT_READ = "audit.read"
    # Từ tuần 2 trở đi (PLAN mục 7):
    CATALOG_MANAGE = "catalog.manage"  # phim, rạp, phòng, sơ đồ ghế
    SHOWTIME_MANAGE = "showtime.manage"  # suất chiếu, bảng giá
    POS_SELL = "pos.sell"  # bán vé tại quầy
    TICKET_CHECKIN = "ticket.checkin"
    REPORT_READ = "report.read"
