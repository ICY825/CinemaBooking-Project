"""Bảng `vouchers`. Chủ sở hữu: module promotions (task 4.3)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.enums import DiscountType, db_enum
from app.common.mixins import Money, RowVersionMixin, TimestampMixin
from app.core.database import Base


class Voucher(Base, TimestampMixin, RowVersionMixin):
    """`used_count` tăng ngay lúc giữ ghế bằng UPDATE có điều kiện `used_count < usage_limit`
    (không vượt giới hạn khi nhiều đơn áp cùng lúc), giảm lại khi đơn bị huỷ/hết hạn."""

    __tablename__ = "vouchers"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)  # luôn lưu chữ hoa
    description: Mapped[str | None] = mapped_column(String(255))
    discount_type: Mapped[DiscountType] = mapped_column(db_enum(DiscountType))
    # percent: 1–100 (%); amount: số tiền VND.
    discount_value: Mapped[Decimal] = mapped_column(Money)
    max_discount: Mapped[Decimal | None] = mapped_column(Money)  # trần giảm cho loại percent
    min_subtotal: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    usage_limit: Mapped[int | None] = mapped_column(Integer)  # None = không giới hạn
    used_count: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(default=True)
