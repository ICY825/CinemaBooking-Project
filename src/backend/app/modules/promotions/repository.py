"""Truy vấn bảng `vouchers`. Chủ sở hữu: module promotions. SQL tay + dataclass (ADR-003)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql


@dataclass(frozen=True)
class VoucherRow:
    id: int
    code: str
    description: str | None
    discount_type: str
    discount_value: Decimal
    max_discount: Decimal | None
    min_subtotal: Decimal
    valid_from: datetime | None
    valid_to: datetime | None
    usage_limit: int | None
    used_count: int
    is_active: bool
    row_version: int


_COLUMNS = """
    id, code, description, discount_type, discount_value, max_discount, min_subtotal,
    valid_from, valid_to, usage_limit, used_count, is_active, row_version
"""
_INSERTABLE = (
    "code",
    "description",
    "discount_type",
    "discount_value",
    "max_discount",
    "min_subtotal",
    "valid_from",
    "valid_to",
    "usage_limit",
    "is_active",
)
_UPDATABLE = tuple(c for c in _INSERTABLE if c not in ("code", "discount_type"))


def list_all(db: Session) -> list[VoucherRow]:
    return sql.query(db, VoucherRow, f"SELECT {_COLUMNS} FROM vouchers ORDER BY id DESC")


def get(db: Session, voucher_id: int) -> VoucherRow | None:
    return sql.query_one(
        db, VoucherRow, f"SELECT {_COLUMNS} FROM vouchers WHERE id = :id", id=voucher_id
    )


def get_by_code(db: Session, code: str) -> VoucherRow | None:
    return sql.query_one(
        db, VoucherRow, f"SELECT {_COLUMNS} FROM vouchers WHERE code = :code", code=code
    )


def create(db: Session, fields: Mapping[str, Any]) -> int:
    columns = [sql.identifier(name, _INSERTABLE) for name in fields]
    return sql.insert(
        db,
        f"""
        INSERT INTO vouchers ({", ".join(columns)}, used_count, row_version)
        VALUES ({", ".join(f":{c}" for c in columns)}, 0, 1)
        """,
        **fields,
    )


def update_fields(
    db: Session, voucher_id: int, expected_row_version: int, fields: Mapping[str, Any]
) -> bool:
    return sql.update_versioned(
        db,
        table="vouchers",
        record_id=voucher_id,
        expected_row_version=expected_row_version,
        fields=fields,
        allowed_columns=_UPDATABLE,
    )


def take_usage(db: Session, voucher_id: int) -> bool:
    """Tăng `used_count` nếu còn lượt. Một câu UPDATE có điều kiện nên hai đơn áp cùng lúc
    không vượt `usage_limit` (InnoDB khoá dòng voucher tới hết transaction)."""
    return (
        sql.execute(
            db,
            """
            UPDATE vouchers SET used_count = used_count + 1
            WHERE id = :id AND (usage_limit IS NULL OR used_count < usage_limit)
            """,
            id=voucher_id,
        )
        == 1
    )


def return_usage(db: Session, voucher_id: int) -> None:
    sql.execute(
        db,
        "UPDATE vouchers SET used_count = used_count - 1 WHERE id = :id AND used_count > 0",
        id=voucher_id,
    )
