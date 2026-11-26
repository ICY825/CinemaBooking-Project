"""Hoá đơn bán hàng (task 5.2). Số hoá đơn `HD<yyyymmdd giờ VN>-<id đơn 6 chữ số>`; giá đã gồm
VAT nên `vat = total * rate / (100 + rate)`, làm tròn xuống đến đồng."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import LOCAL_TZ
from app.modules.invoices import repository as invoices_repository
from app.modules.invoices.repository import InvoiceRow


def vat_included(total: Decimal, rate_percent: int) -> Decimal:
    return (total * rate_percent / (100 + rate_percent)).quantize(Decimal(1), rounding=ROUND_DOWN)


def issue(
    db: Session, *, reservation_id: int, subtotal: Decimal, discount: Decimal, total: Decimal
) -> None:
    """Sinh hoá đơn cho đơn vừa xác nhận (trong transaction của caller). Gọi lại không tạo trùng."""
    if invoices_repository.get_by_reservation(db, reservation_id) is not None:
        return
    day = datetime.now(UTC).astimezone(LOCAL_TZ).strftime("%Y%m%d")
    invoices_repository.create(
        db,
        reservation_id=reservation_id,
        number=f"HD{day}-{reservation_id:06d}",
        subtotal=subtotal,
        discount=discount,
        vat=vat_included(total, settings.VAT_RATE_PERCENT),
        total=total,
    )


def get(db: Session, reservation_id: int) -> InvoiceRow | None:
    return invoices_repository.get_by_reservation(db, reservation_id)
