"""Truy vấn bảng `payments`. Chủ sở hữu: module payments. SQL tay + dataclass (ADR-003)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.enums import PaymentStatus


@dataclass(frozen=True)
class PaymentRow:
    id: int
    reservation_id: int
    provider: str
    amount: Decimal
    status: str
    provider_txn_id: str | None
    idempotency_key: str
    paid_at: datetime | None
    row_version: int
    created_at: datetime


_COLUMNS = """
    id, reservation_id, provider, amount, status, provider_txn_id, idempotency_key, paid_at,
    row_version, created_at
"""


def get(db: Session, payment_id: int) -> PaymentRow | None:
    return sql.query_one(
        db, PaymentRow, f"SELECT {_COLUMNS} FROM payments WHERE id = :id", id=payment_id
    )


def get_by_key(db: Session, idempotency_key: str) -> PaymentRow | None:
    return sql.query_one(
        db,
        PaymentRow,
        f"SELECT {_COLUMNS} FROM payments WHERE idempotency_key = :key",
        key=idempotency_key,
    )


def list_for_reservation(db: Session, reservation_id: int) -> list[PaymentRow]:
    return sql.query(
        db,
        PaymentRow,
        f"SELECT {_COLUMNS} FROM payments WHERE reservation_id = :rid ORDER BY id",
        rid=reservation_id,
    )


def create(
    db: Session, *, reservation_id: int, provider: str, amount: Decimal, idempotency_key: str
) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO payments
            (reservation_id, provider, amount, status, idempotency_key, row_version)
        VALUES
            (:reservation_id, :provider, :amount, :status, :key, 1)
        """,
        reservation_id=reservation_id,
        provider=provider,
        amount=amount,
        status=PaymentStatus.PENDING,
        key=idempotency_key,
    )


def change_status(
    db: Session,
    payment_id: int,
    *,
    from_status: str,
    to_status: str,
    provider_txn_id: str | None = None,
    paid_at: datetime | None = None,
    raw_payload: dict[str, Any] | None = None,
) -> bool:
    """Đổi trạng thái có điều kiện: IPN gửi lặp hoặc hai IPN đến cùng lúc thì chỉ một lần
    được xử lý (InnoDB khoá dòng payment tới hết transaction)."""
    return (
        sql.execute(
            db,
            """
            UPDATE payments
            SET status = :to_status,
                provider_txn_id = COALESCE(:provider_txn_id, provider_txn_id),
                paid_at = COALESCE(:paid_at, paid_at),
                raw_payload = COALESCE(:raw_payload, raw_payload),
                row_version = row_version + 1, updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND status = :from_status
            """,
            id=payment_id,
            from_status=from_status,
            to_status=to_status,
            provider_txn_id=provider_txn_id,
            paid_at=paid_at,
            raw_payload=json.dumps(raw_payload, ensure_ascii=False) if raw_payload else None,
        )
        == 1
    )


# ---- Hoàn tiền (task 5.3) --------------------------------------------------------------


def insert_refund(
    db: Session,
    *,
    reservation_id: int,
    ticket_id: int | None,
    payment_id: int | None,
    amount: Decimal,
    reason: str,
    created_by_id: int | None,
) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO refunds (reservation_id, ticket_id, payment_id, amount, reason, created_by_id)
        VALUES (:reservation_id, :ticket_id, :payment_id, :amount, :reason, :created_by_id)
        """,
        reservation_id=reservation_id,
        ticket_id=ticket_id,
        payment_id=payment_id,
        amount=amount,
        reason=reason,
        created_by_id=created_by_id,
    )


def refunded_total(db: Session, reservation_id: int) -> Decimal:
    value = sql.scalar(
        db,
        "SELECT COALESCE(SUM(amount), 0) FROM refunds WHERE reservation_id = :rid",
        rid=reservation_id,
    )
    return Decimal(str(value or 0))


def succeeded_payment_id(db: Session, reservation_id: int) -> int | None:
    found = sql.scalar(
        db,
        """
        SELECT id FROM payments WHERE reservation_id = :rid AND status = :status
        ORDER BY id LIMIT 1
        """,
        rid=reservation_id,
        status=PaymentStatus.SUCCEEDED,
    )
    return int(found) if found is not None else None


def create_settled(
    db: Session,
    *,
    reservation_id: int,
    provider: str,
    amount: Decimal,
    idempotency_key: str,
    paid_at: datetime,
) -> int:
    """Giao dịch đã thu ngay (tiền mặt tại quầy): ghi thẳng trạng thái `succeeded`."""
    return sql.insert(
        db,
        """
        INSERT INTO payments
            (reservation_id, provider, amount, status, idempotency_key, paid_at, row_version)
        VALUES
            (:reservation_id, :provider, :amount, :status, :key, :paid_at, 1)
        """,
        reservation_id=reservation_id,
        provider=provider,
        amount=amount,
        status=PaymentStatus.SUCCEEDED,
        key=idempotency_key,
        paid_at=paid_at,
    )
