"""Truy vấn bảng `cinemas`. Chủ sở hữu: module cinemas. SQL tay + dataclass (ADR-003).

Phòng chiếu và sơ đồ ghế (`auditoriums`, `seats`) thêm vào đây ở task 2.2.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql


@dataclass(frozen=True)
class CinemaRow:
    id: int
    name: str
    city: str
    address: str
    phone: str | None


_COLUMNS = "id, name, city, address, phone"


def list_active(db: Session, *, city: str | None = None) -> list[CinemaRow]:
    clauses = ["deleted_at IS NULL"]
    params: dict[str, Any] = {}
    if city:
        clauses.append("city = :city")
        params["city"] = city
    return sql.query(
        db,
        CinemaRow,
        f"SELECT {_COLUMNS} FROM cinemas {sql.where(clauses)} ORDER BY name ASC, id ASC",
        **params,
    )


def exists(db: Session, cinema_id: int) -> bool:
    found = sql.scalar(
        db, "SELECT 1 FROM cinemas WHERE id = :id AND deleted_at IS NULL", id=cinema_id
    )
    return found is not None
