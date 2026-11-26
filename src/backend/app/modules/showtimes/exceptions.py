"""Lỗi riêng của module suất chiếu (SPEC mục 3.2)."""

from __future__ import annotations

from app.middleware.error_handler import AppError


def showtime_conflict(conflicting_ids: list[int]) -> AppError:
    return AppError(
        "SHOWTIME_CONFLICT",
        "Phòng chiếu đã có suất khác trong khoảng thời gian này (tính cả thời gian dọn phòng).",
        status_code=409,
        details={"conflicting_showtime_ids": conflicting_ids},
    )
