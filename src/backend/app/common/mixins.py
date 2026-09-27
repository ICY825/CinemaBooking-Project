"""Cột dùng chung cho các bảng nghiệp vụ (ERD mục "Quy ước").

- `TimestampMixin`: created_at/updated_at. Repository SQL tay phải tự đặt
  `updated_at = CURRENT_TIMESTAMP` khi UPDATE (xem `app/common/db.py`).
- `RowVersionMixin`: khoá lạc quan. `update_versioned` kiểm và tăng cột này trong cùng câu
  UPDATE; ORM không tự quản lý nữa.
- `SoftDeleteMixin`: xoá mềm cho dữ liệu còn được tham chiếu lịch sử (phim, rạp, phòng).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, Numeric, func
from sqlalchemy.orm import Mapped, mapped_column


# Tiền VND lưu NUMERIC(12,2), không dùng số thực (PRD BR7).
Money = Numeric(12, 2)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RowVersionMixin:
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
