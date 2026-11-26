"""Bảng `reservations`, `tickets`. Chủ sở hữu: module bookings (task 4.1–5.3)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.enums import ReservationStatus, SalesChannel, TicketStatus, db_enum
from app.common.mixins import Money, RowVersionMixin, TimestampMixin
from app.core.database import Base


if TYPE_CHECKING:
    from app.modules.payments.models import Payment


class Reservation(Base, TimestampMixin, RowVersionMixin):
    __tablename__ = "reservations"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    # Null với khách lẻ mua tại quầy không có tài khoản.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # nhân viên quầy
    showtime_id: Mapped[int] = mapped_column(ForeignKey("showtimes.id"), index=True)
    channel: Mapped[SalesChannel] = mapped_column(
        db_enum(SalesChannel), default=SalesChannel.ONLINE
    )
    status: Mapped[ReservationStatus] = mapped_column(
        db_enum(ReservationStatus), default=ReservationStatus.PENDING, index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subtotal: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    discount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    voucher_id: Mapped[int | None] = mapped_column(ForeignKey("vouchers.id"))
    # Đơn bù chênh lệch khi đổi vé (task 5.3): trả xong thì vé này bị thay bằng vé mới.
    exchange_ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("tickets.id", use_alter=True, name="fk_reservations_exchange_ticket_id_tickets")
    )

    tickets: Mapped[list[Ticket]] = relationship(
        back_populates="reservation", foreign_keys="Ticket.reservation_id"
    )
    payments: Mapped[list[Payment]] = relationship(back_populates="reservation")


class ReservationCombo(Base):
    """Combo kèm đơn, giá chốt lúc đặt (`unit_price`)."""

    __tablename__ = "reservation_combos"
    __table_args__ = (UniqueConstraint("reservation_id", "combo_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    reservation_id: Mapped[int] = mapped_column(
        ForeignKey("reservations.id", ondelete="CASCADE"), index=True
    )
    combo_id: Mapped[int] = mapped_column(ForeignKey("combos.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Money)


class Ticket(Base, TimestampMixin):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    reservation_id: Mapped[int] = mapped_column(ForeignKey("reservations.id"), index=True)
    showtime_seat_id: Mapped[int] = mapped_column(ForeignKey("showtime_seats.id"))
    code: Mapped[str] = mapped_column(String(64), unique=True)  # token ngẫu nhiên in trong QR
    price: Mapped[Decimal] = mapped_column(Money)
    # Phần tiền khách thực trả cho vé (giá vé chia theo tỉ lệ giảm giá của đơn; vé đổi = tiền
    # vé cũ + chênh lệch). Căn cứ tính tiền hoàn (SPEC mục 8).
    paid_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    status: Mapped[TicketStatus] = mapped_column(db_enum(TicketStatus), default=TicketStatus.VALID)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checked_in_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # Vé sinh ra do đổi từ vé khác; vé đã đổi một lần không đổi tiếp (PRD F6.4).
    exchanged_from_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id"))

    reservation: Mapped[Reservation] = relationship(
        back_populates="tickets", foreign_keys=[reservation_id]
    )
