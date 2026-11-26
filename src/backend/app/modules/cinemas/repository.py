"""Truy vấn bảng `cinemas`, `auditoriums`, `seats`. Chủ sở hữu: module cinemas.
SQL tay + dataclass (ADR-003)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.utils import same_name


# ---- Rạp -------------------------------------------------------------------------------


@dataclass(frozen=True)
class CinemaRow:
    id: int
    name: str
    city: str
    address: str
    phone: str | None
    row_version: int


_CINEMA_COLUMNS = "id, name, city, address, phone, row_version"
_CINEMA_UPDATABLE = ("name", "city", "address", "phone")


def list_active(db: Session, *, city: str | None = None) -> list[CinemaRow]:
    clauses = ["deleted_at IS NULL"]
    params: dict[str, Any] = {}
    if city:
        clauses.append("city = :city")
        params["city"] = city
    return sql.query(
        db,
        CinemaRow,
        f"SELECT {_CINEMA_COLUMNS} FROM cinemas {sql.where(clauses)} ORDER BY name ASC, id ASC",
        **params,
    )


def get(db: Session, cinema_id: int) -> CinemaRow | None:
    return sql.query_one(
        db,
        CinemaRow,
        f"SELECT {_CINEMA_COLUMNS} FROM cinemas WHERE id = :id AND deleted_at IS NULL",
        id=cinema_id,
    )


def exists(db: Session, cinema_id: int) -> bool:
    found = sql.scalar(
        db, "SELECT 1 FROM cinemas WHERE id = :id AND deleted_at IS NULL", id=cinema_id
    )
    return found is not None


def name_taken(db: Session, name: str, *, exclude_id: int | None = None) -> bool:
    """Tính cả rạp đã xoá mềm (cột `name` UNIQUE trên toàn bảng). Không phân biệt hoa thường,
    so trong Python (xem `same_name`); số rạp nhỏ."""
    names = sql.column(
        db, "SELECT name FROM cinemas WHERE id <> :exclude_id", exclude_id=exclude_id or 0
    )
    return any(same_name(existing, name) for existing in names)


def create(db: Session, fields: Mapping[str, Any]) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO cinemas (name, city, address, phone, row_version)
        VALUES (:name, :city, :address, :phone, 1)
        """,
        **fields,
    )


def update_fields(
    db: Session, cinema_id: int, expected_row_version: int, fields: Mapping[str, Any]
) -> bool:
    return sql.update_versioned(
        db,
        table="cinemas",
        record_id=cinema_id,
        expected_row_version=expected_row_version,
        fields=fields,
        allowed_columns=_CINEMA_UPDATABLE,
    )


def soft_delete(db: Session, cinema_id: int) -> None:
    """Xoá mềm rạp cùng mọi phòng của rạp."""
    for table, key in (("auditoriums", "cinema_id"), ("cinemas", "id")):
        sql.execute(
            db,
            f"""
            UPDATE {table}
            SET deleted_at = CURRENT_TIMESTAMP, row_version = row_version + 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE {key} = :cinema_id AND deleted_at IS NULL
            """,
            cinema_id=cinema_id,
        )


# ---- Phòng chiếu -----------------------------------------------------------------------


@dataclass(frozen=True)
class AuditoriumRow:
    id: int
    cinema_id: int
    name: str
    cleaning_minutes: int
    seat_count: int
    row_version: int


_AUDITORIUM_SELECT = """
    SELECT a.id, a.cinema_id, a.name, a.cleaning_minutes, a.row_version,
        (SELECT COUNT(*) FROM seats s WHERE s.auditorium_id = a.id AND s.is_active = 1)
            AS seat_count
    FROM auditoriums a
"""
_AUDITORIUM_UPDATABLE = ("name", "cleaning_minutes")


def list_auditoriums(db: Session, cinema_id: int) -> list[AuditoriumRow]:
    return sql.query(
        db,
        AuditoriumRow,
        f"""
        {_AUDITORIUM_SELECT}
        WHERE a.cinema_id = :cinema_id AND a.deleted_at IS NULL
        ORDER BY a.name ASC, a.id ASC
        """,
        cinema_id=cinema_id,
    )


def get_auditorium(db: Session, auditorium_id: int) -> AuditoriumRow | None:
    """Phòng chưa xoá mềm, thuộc rạp chưa xoá mềm."""
    return sql.query_one(
        db,
        AuditoriumRow,
        f"""
        {_AUDITORIUM_SELECT}
        JOIN cinemas c ON c.id = a.cinema_id
        WHERE a.id = :id AND a.deleted_at IS NULL AND c.deleted_at IS NULL
        """,
        id=auditorium_id,
    )


def auditorium_ids_of_cinema(db: Session, cinema_id: int) -> list[int]:
    return sql.column(
        db,
        "SELECT id FROM auditoriums WHERE cinema_id = :cinema_id AND deleted_at IS NULL",
        cinema_id=cinema_id,
    )


def auditorium_name_taken(
    db: Session, cinema_id: int, name: str, *, exclude_id: int | None = None
) -> bool:
    """Tính cả phòng đã xoá mềm (UNIQUE(cinema_id, name)). Không phân biệt hoa thường."""
    names = sql.column(
        db,
        "SELECT name FROM auditoriums WHERE cinema_id = :cinema_id AND id <> :exclude_id",
        cinema_id=cinema_id,
        exclude_id=exclude_id or 0,
    )
    return any(same_name(existing, name) for existing in names)


def create_auditorium(db: Session, cinema_id: int, name: str, cleaning_minutes: int) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO auditoriums (cinema_id, name, cleaning_minutes, row_version)
        VALUES (:cinema_id, :name, :cleaning_minutes, 1)
        """,
        cinema_id=cinema_id,
        name=name,
        cleaning_minutes=cleaning_minutes,
    )


def update_auditorium(
    db: Session, auditorium_id: int, expected_row_version: int, fields: Mapping[str, Any]
) -> bool:
    """Gọi với `fields` rỗng chỉ để kiểm và tăng `row_version` (ví dụ khi lưu sơ đồ ghế)."""
    return sql.update_versioned(
        db,
        table="auditoriums",
        record_id=auditorium_id,
        expected_row_version=expected_row_version,
        fields=fields,
        allowed_columns=_AUDITORIUM_UPDATABLE,
    )


def soft_delete_auditorium(db: Session, auditorium_id: int) -> None:
    sql.execute(
        db,
        """
        UPDATE auditoriums
        SET deleted_at = CURRENT_TIMESTAMP, row_version = row_version + 1,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :id AND deleted_at IS NULL
        """,
        id=auditorium_id,
    )


@dataclass(frozen=True)
class AuditoriumInfo:
    """Phòng kèm tên rạp, cho module khác hiển thị (gồm cả phòng/rạp đã xoá mềm)."""

    id: int
    name: str
    cinema_id: int
    cinema_name: str
    cleaning_minutes: int
    is_deleted: bool


def auditorium_infos(db: Session, auditorium_ids: Sequence[int]) -> dict[int, AuditoriumInfo]:
    if not auditorium_ids:
        return {}
    placeholders, params = sql.in_params("auditorium_id", auditorium_ids)
    rows = sql.query(
        db,
        AuditoriumInfo,
        f"""
        SELECT a.id, a.name, a.cinema_id, c.name AS cinema_name, a.cleaning_minutes,
            CASE WHEN a.deleted_at IS NULL AND c.deleted_at IS NULL THEN 0 ELSE 1 END
                AS is_deleted
        FROM auditoriums a JOIN cinemas c ON c.id = a.cinema_id
        WHERE a.id IN ({placeholders})
        """,
        **params,
    )
    return {row.id: row for row in rows}


def lock_auditorium(db: Session, auditorium_id: int) -> None:
    """Khoá dòng phòng chiếu tới hết transaction để các thao tác xếp lịch trên cùng phòng chạy
    lần lượt (InnoDB khoá dòng khớp UPDATE kể cả khi giá trị không đổi; SQLite khoá cả DB khi
    ghi). Dùng thay `SELECT ... FOR UPDATE` vì SQLite không có cú pháp này."""
    sql.execute(
        db,
        "UPDATE auditoriums SET cleaning_minutes = cleaning_minutes WHERE id = :id",
        id=auditorium_id,
    )


# ---- Ghế -------------------------------------------------------------------------------


@dataclass(frozen=True)
class SeatRow:
    id: int
    row_label: str
    col_number: int
    seat_type: str
    is_active: bool


def list_seats(db: Session, auditorium_id: int, *, active_only: bool) -> list[SeatRow]:
    """Sắp theo thứ tự hiển thị: A..Z rồi AA..ZZ, trong hàng theo số ghế."""
    active = "AND is_active = 1" if active_only else ""
    return sql.query(
        db,
        SeatRow,
        f"""
        SELECT id, row_label, col_number, seat_type, is_active FROM seats
        WHERE auditorium_id = :auditorium_id {active}
        ORDER BY LENGTH(row_label) ASC, row_label ASC, col_number ASC
        """,
        auditorium_id=auditorium_id,
    )


def insert_seats(db: Session, auditorium_id: int, seats: Sequence[Mapping[str, Any]]) -> int:
    return sql.execute_many(
        db,
        """
        INSERT INTO seats (auditorium_id, row_label, col_number, seat_type, is_active)
        VALUES (:auditorium_id, :row_label, :col_number, :seat_type, 1)
        """,
        [{**seat, "auditorium_id": auditorium_id} for seat in seats],
    )


def update_seats(db: Session, changes: Sequence[Mapping[str, Any]]) -> int:
    """Mỗi phần tử `{id, seat_type, is_active}`."""
    return sql.execute_many(
        db,
        "UPDATE seats SET seat_type = :seat_type, is_active = :is_active WHERE id = :id",
        changes,
    )
