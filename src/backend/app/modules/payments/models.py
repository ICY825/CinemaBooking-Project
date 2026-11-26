"""Bảng `payments`. Chủ sở hữu: module payments (task 5.1)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.enums import PaymentProvider, PaymentStatus, db_enum
from app.common.mixins import Money, RowVersionMixin, TimestampMixin
from app.core.database import Base


if TYPE_CHECKING:
    from app.modules.bookings.models import Reservation


class Payment(Base, TimestampMixin, RowVersionMixin):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("reservations.id"), index=True)
    provider: Mapped[PaymentProvider] = mapped_column(db_enum(PaymentProvider))
    amount: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[PaymentStatus] = mapped_column(
        db_enum(PaymentStatus), default=PaymentStatus.PENDING
    )
    provider_txn_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    # Gửi lại cùng khoá (retry, webhook lặp) không tạo giao dịch thứ hai.
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    raw_payload: Mapped[dict | None] = mapped_column(JSON)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    reservation: Mapped[Reservation] = relationship(back_populates="payments")


class Refund(Base):
    """Một khoản hoàn tiền (huỷ vé theo chính sách, huỷ suất, tiền về khi đơn đã hết hạn).
    Doanh thu = tiền thanh toán thành công - tổng `refunds.amount` (PRD F8.1)."""

    __tablename__ = "refunds"

    id: Mapped[int] = mapped_column(primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("reservations.id"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id"))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id"))
    amount: Mapped[Decimal] = mapped_column(Money)
    reason: Mapped[str] = mapped_column(String(40))  # ticket_cancel | showtime_cancel | ...
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
