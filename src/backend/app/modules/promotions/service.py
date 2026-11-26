"""Use case mã giảm giá (PRD F5.3, task 4.3).

Giảm giá tính trên tạm tính của đơn (vé + combo):
- `percent`: `subtotal * value / 100`, không vượt `max_discount` (nếu có);
- `amount`: `value`;
luôn không vượt tạm tính, làm tròn xuống đến đồng.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.enums import DiscountType
from app.common.utils import expect
from app.core.exceptions import (
    duplicate_resource,
    resource_not_found,
    validation_error,
    version_conflict,
)
from app.middleware.error_handler import AppError
from app.modules.audit_logs.service import record_audit, snapshot
from app.modules.promotions import repository as vouchers_repository
from app.modules.promotions.repository import VoucherRow
from app.modules.promotions.schemas import (
    VoucherCheckOut,
    VoucherCreate,
    VoucherOut,
    VoucherUpdate,
)


_REASONS = {
    "not_found": "Mã giảm giá không tồn tại.",
    "inactive": "Mã giảm giá đã ngừng áp dụng.",
    "not_started": "Mã giảm giá chưa tới thời gian áp dụng.",
    "expired": "Mã giảm giá đã hết hạn.",
    "min_subtotal": "Đơn hàng chưa đạt giá trị tối thiểu để dùng mã.",
    "exhausted": "Mã giảm giá đã hết lượt sử dụng.",
}


def voucher_invalid(reason: str, **extra: Any) -> AppError:
    return AppError(
        "VOUCHER_INVALID",
        _REASONS[reason],
        status_code=422,
        details={"reason": reason, **extra},
    )


def _view(row: VoucherRow) -> VoucherOut:
    return VoucherOut.model_validate(row, from_attributes=True)


def compute_discount(voucher: VoucherRow, subtotal: Decimal) -> Decimal:
    if voucher.discount_type == DiscountType.PERCENT:
        discount = subtotal * voucher.discount_value / 100
        if voucher.max_discount is not None:
            discount = min(discount, voucher.max_discount)
    else:
        discount = voucher.discount_value
    return min(discount, subtotal).quantize(Decimal(1), rounding=ROUND_DOWN)


def _usable(db: Session, code: str, subtotal: Decimal, now: datetime) -> VoucherRow:
    voucher = vouchers_repository.get_by_code(db, code.strip().upper())
    if voucher is None:
        raise voucher_invalid("not_found")
    if not voucher.is_active:
        raise voucher_invalid("inactive")
    if voucher.valid_from and now < voucher.valid_from:
        raise voucher_invalid("not_started")
    if voucher.valid_to and now >= voucher.valid_to:
        raise voucher_invalid("expired")
    if subtotal < voucher.min_subtotal:
        raise voucher_invalid("min_subtotal", min_subtotal=float(voucher.min_subtotal))
    if voucher.usage_limit is not None and voucher.used_count >= voucher.usage_limit:
        raise voucher_invalid("exhausted")
    return voucher


# ---- Dùng bởi module bookings ----------------------------------------------------------


def redeem(db: Session, code: str, subtotal: Decimal) -> tuple[int, Decimal]:
    """Kiểm mã, giữ một lượt dùng (trong transaction của caller) và trả (voucher_id, giảm)."""
    voucher = _usable(db, code, subtotal, datetime.now(UTC))
    if not vouchers_repository.take_usage(db, voucher.id):
        raise voucher_invalid("exhausted")  # lượt cuối vừa bị đơn khác lấy
    return voucher.id, compute_discount(voucher, subtotal)


def give_back(db: Session, voucher_id: int) -> None:
    """Trả lại lượt dùng khi đơn bị huỷ hoặc hết hạn (trong transaction của caller)."""
    vouchers_repository.return_usage(db, voucher_id)


def codes_by_id(db: Session, voucher_ids: list[int]) -> dict[int, str]:
    result = {}
    for voucher_id in set(voucher_ids):
        voucher = vouchers_repository.get(db, voucher_id)
        if voucher is not None:
            result[voucher_id] = voucher.code
    return result


# ---- Khách hàng: xem trước mức giảm ----------------------------------------------------


def check_voucher(db: Session, *, code: str, subtotal: Decimal) -> VoucherCheckOut:
    voucher = _usable(db, code, subtotal, datetime.now(UTC))
    discount = compute_discount(voucher, subtotal)
    return VoucherCheckOut(
        code=voucher.code, subtotal=subtotal, discount=discount, total=subtotal - discount
    )


# ---- Quản trị --------------------------------------------------------------------------


def list_vouchers(db: Session) -> list[VoucherOut]:
    return [_view(v) for v in vouchers_repository.list_all(db)]


def create_voucher(
    db: Session, *, actor_id: int, body: VoucherCreate, ip: str | None
) -> VoucherOut:
    duplicate = duplicate_resource("code", "Mã giảm giá đã tồn tại.")
    if vouchers_repository.get_by_code(db, body.code) is not None:
        raise duplicate
    try:
        voucher_id = vouchers_repository.create(db, body.model_dump())
    except IntegrityError as exc:
        db.rollback()
        raise duplicate from exc
    voucher = expect(vouchers_repository.get(db, voucher_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="voucher.create",
        entity_type="vouchers",
        entity_id=voucher_id,
        after=snapshot(voucher),
        ip=ip,
    )
    db.commit()
    return _view(voucher)


_NULLABLE = {"description", "max_discount", "valid_from", "valid_to", "usage_limit"}


def update_voucher(
    db: Session, *, actor_id: int, voucher_id: int, body: VoucherUpdate, ip: str | None
) -> VoucherOut:
    before = vouchers_repository.get(db, voucher_id)
    if before is None:
        raise resource_not_found("Mã giảm giá")
    changes = {
        k: v
        for k, v in body.model_dump(exclude_unset=True, exclude={"row_version"}).items()
        if v is not None or k in _NULLABLE
    }
    value = changes.get("discount_value", before.discount_value)
    valid_from = changes.get("valid_from", before.valid_from)
    valid_to = changes.get("valid_to", before.valid_to)
    if before.discount_type == DiscountType.PERCENT and not 0 < value <= 100:
        raise validation_error("Giảm theo phần trăm phải trong khoảng (0, 100].")
    if valid_from and valid_to and valid_to <= valid_from:
        raise validation_error("valid_to phải sau valid_from.")
    if not vouchers_repository.update_fields(db, voucher_id, body.row_version, changes):
        db.rollback()
        raise version_conflict()
    voucher = expect(vouchers_repository.get(db, voucher_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="voucher.update",
        entity_type="vouchers",
        entity_id=voucher_id,
        before=snapshot(before),
        after=snapshot(voucher),
        ip=ip,
    )
    db.commit()
    return _view(voucher)
