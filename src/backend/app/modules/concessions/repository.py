"""Truy vấn bảng `combos`. Chủ sở hữu: module concessions. SQL tay + dataclass (ADR-003)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql


@dataclass(frozen=True)
class ComboRow:
    id: int
    name: str
    description: str | None
    price: Decimal
    is_active: bool
    row_version: int


_COLUMNS = "id, name, description, price, is_active, row_version"
_UPDATABLE = ("name", "description", "price", "is_active")


def list_combos(db: Session, *, active_only: bool) -> list[ComboRow]:
    where = "WHERE is_active = 1" if active_only else ""
    return sql.query(db, ComboRow, f"SELECT {_COLUMNS} FROM combos {where} ORDER BY price, id")


def get(db: Session, combo_id: int) -> ComboRow | None:
    return sql.query_one(db, ComboRow, f"SELECT {_COLUMNS} FROM combos WHERE id = :id", id=combo_id)


def get_many(db: Session, combo_ids: Sequence[int]) -> list[ComboRow]:
    if not combo_ids:
        return []
    placeholders, params = sql.in_params("combo_id", combo_ids)
    return sql.query(
        db, ComboRow, f"SELECT {_COLUMNS} FROM combos WHERE id IN ({placeholders})", **params
    )


def names(db: Session, *, exclude_id: int | None = None) -> list[str]:
    return sql.column(
        db, "SELECT name FROM combos WHERE id <> :exclude_id", exclude_id=exclude_id or 0
    )


def create(db: Session, fields: Mapping[str, Any]) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO combos (name, description, price, is_active, row_version)
        VALUES (:name, :description, :price, :is_active, 1)
        """,
        **fields,
    )


def update_fields(
    db: Session, combo_id: int, expected_row_version: int, fields: Mapping[str, Any]
) -> bool:
    return sql.update_versioned(
        db,
        table="combos",
        record_id=combo_id,
        expected_row_version=expected_row_version,
        fields=fields,
        allowed_columns=_UPDATABLE,
    )
