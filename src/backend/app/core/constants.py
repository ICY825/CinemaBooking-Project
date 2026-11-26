"""Mã quyền (permission) dùng trong `require_permission`.

Vai trò là giá trị cố định trong `users.role` (`UserRole`); vai trò nào có quyền nào do
`app/core/permissions.py::ROLE_PERMISSIONS` quyết định. Các class dưới đây chỉ là hằng
chuỗi để tránh gõ nhầm.
"""

from __future__ import annotations

from datetime import timedelta, timezone


# Giờ Việt Nam (UTC+7, không có giờ mùa hè). Dùng múi cố định thay cho ZoneInfo vì Windows không
# có sẵn cơ sở dữ liệu múi giờ (cần gói tzdata). Chỉ dùng để quy đổi "hôm nay" theo giờ địa
# phương; DB luôn lưu UTC (SPEC mục 1).
LOCAL_TZ = timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")


class PermissionCode:
    USER_MANAGE = "user.manage"
    AUDIT_READ = "audit.read"
    # Từ tuần 2 trở đi (PLAN mục 7):
    CATALOG_MANAGE = "catalog.manage"  # phim, rạp, phòng, sơ đồ ghế
    SHOWTIME_MANAGE = "showtime.manage"  # suất chiếu, bảng giá
    PROMOTION_MANAGE = "promotion.manage"  # mã giảm giá
    POS_SELL = "pos.sell"  # bán vé tại quầy
    TICKET_CHECKIN = "ticket.checkin"
    REPORT_READ = "report.read"
