"""Truy vấn bảng `invoices`. Chủ sở hữu: module invoices. SQL tay + dataclass (ADR-003)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.common import db as sql


@dataclass(frozen=True)
class InvoiceRow:
    id: int
    reservation_id: int
    number: str
    subtotal: Decimal
    discount: Decimal
    vat: Decimal
    total: Decimal
    created_at: datetime


_COLUMNS = "id, reservation_id, number, subtotal, discount, vat, total, created_at"


def get_by_reservation(db: Session, reservation_id: int) -> InvoiceRow | None:
    return sql.query_one(
        db,
        InvoiceRow,
        f"SELECT {_COLUMNS} FROM invoices WHERE reservation_id = :rid",
        rid=reservation_id,
    )


def create(
    db: Session,
    *,
    reservation_id: int,
    number: str,
    subtotal: Decimal,
    discount: Decimal,
    vat: Decimal,
    total: Decimal,
) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO invoices (reservation_id, number, subtotal, discount, vat, total)
        VALUES (:reservation_id, :number, :subtotal, :discount, :vat, :total)
        """,
        reservation_id=reservation_id,
        number=number,
        subtotal=subtotal,
        discount=discount,
        vat=vat,
        total=total,
    )
