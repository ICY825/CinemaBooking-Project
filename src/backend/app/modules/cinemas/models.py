"""Bảng `cinemas`, `auditoriums`, `seats`. Chủ sở hữu: module cinemas."""

from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.enums import SeatType, db_enum
from app.common.mixins import RowVersionMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base


class Cinema(Base, TimestampMixin, RowVersionMixin, SoftDeleteMixin):
    __tablename__ = "cinemas"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    city: Mapped[str] = mapped_column(String(60), index=True)
    address: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(20))

    auditoriums: Mapped[list[Auditorium]] = relationship(back_populates="cinema")


class Auditorium(Base, TimestampMixin, RowVersionMixin, SoftDeleteMixin):
    __tablename__ = "auditoriums"
    __table_args__ = (UniqueConstraint("cinema_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cinema_id: Mapped[int] = mapped_column(ForeignKey("cinemas.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    # Thời gian dọn phòng giữa hai suất, dùng khi kiểm tra trùng lịch (PRD F4.2).
    cleaning_minutes: Mapped[int] = mapped_column(Integer, default=15)

    cinema: Mapped[Cinema] = relationship(back_populates="auditoriums")
    seats: Mapped[list[Seat]] = relationship(
        back_populates="auditorium", order_by="(Seat.row_label, Seat.col_number)"
    )


class Seat(Base):
    __tablename__ = "seats"
    __table_args__ = (UniqueConstraint("auditorium_id", "row_label", "col_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    auditorium_id: Mapped[int] = mapped_column(
        ForeignKey("auditoriums.id", ondelete="CASCADE"), index=True
    )
    row_label: Mapped[str] = mapped_column(String(3))
    col_number: Mapped[int] = mapped_column(Integer)
    seat_type: Mapped[SeatType] = mapped_column(db_enum(SeatType), default=SeatType.STANDARD)
    is_active: Mapped[bool] = mapped_column(default=True)

    auditorium: Mapped[Auditorium] = relationship(back_populates="seats")
