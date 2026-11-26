"""Bảng `combos`. Chủ sở hữu: module concessions (task 4.3)."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.mixins import Money, RowVersionMixin, TimestampMixin
from app.core.database import Base


class Combo(Base, TimestampMixin, RowVersionMixin):
    __tablename__ = "combos"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    price: Mapped[Decimal] = mapped_column(Money)
    is_active: Mapped[bool] = mapped_column(default=True)
