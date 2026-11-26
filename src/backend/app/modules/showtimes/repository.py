"""Truy vấn bảng `showtimes`, `showtime_seats`, `price_rules`, `holidays`. Chủ sở hữu: module
showtimes. SQL tay + dataclass (ADR-003).

Thời gian truyền vào và đọc ra luôn là UTC; mọi phép cộng thời gian (thời lượng phim, thời gian
dọn phòng) làm ở Python để SQL chạy giống nhau trên MySQL và SQLite.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.enums import ShowtimeSeatStatus, ShowtimeStatus
from app.common.utils.pagination import PageParams


# ---- Suất chiếu ------------------------------------------------------------------------


@dataclass(frozen=True)
class ShowtimeRow:
    id: int
    movie_id: int
    auditorium_id: int
    starts_at: datetime
    ends_at: datetime
    format: str
    base_price: Decimal
    status: str
    row_version: int
    created_at: datetime
    updated_at: datetime


_COLUMNS = """
    id, movie_id, auditorium_id, starts_at, ends_at, `format`, base_price, status, row_version,
    created_at, updated_at
"""
_UPDATABLE = ("auditorium_id", "starts_at", "ends_at", "format", "base_price", "status")


def get(db: Session, showtime_id: int) -> ShowtimeRow | None:
    return sql.query_one(
        db, ShowtimeRow, f"SELECT {_COLUMNS} FROM showtimes WHERE id = :id", id=showtime_id
    )


def list_page(
    db: Session,
    page_params: PageParams,
    *,
    movie_id: int | None = None,
    auditorium_ids: Sequence[int] | None = None,
    starts_from: datetime | None = None,
    starts_before: datetime | None = None,
    format: str | None = None,
    status: str | None = None,
) -> tuple[list[ShowtimeRow], int]:
    """`auditorium_ids` khác None nghĩa là chỉ lấy suất tại các phòng đó (rỗng thì không có)."""
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if movie_id is not None:
        clauses.append("movie_id = :movie_id")
        params["movie_id"] = movie_id
    if auditorium_ids is not None:
        placeholders, id_params = sql.in_params("auditorium_id", auditorium_ids)
        clauses.append(f"auditorium_id IN ({placeholders})")
        params.update(id_params)
    if starts_from is not None:
        clauses.append("starts_at >= :starts_from")
        params["starts_from"] = starts_from
    if starts_before is not None:
        clauses.append("starts_at < :starts_before")
        params["starts_before"] = starts_before
    if format:
        clauses.append("`format` = :format")
        params["format"] = format
    if status:
        clauses.append("status = :status")
        params["status"] = status
    where = sql.where(clauses)

    total = sql.scalar(db, f"SELECT COUNT(*) FROM showtimes {where}", **params)
    items = sql.query(
        db,
        ShowtimeRow,
        f"""
        SELECT {_COLUMNS} FROM showtimes {where}
        ORDER BY starts_at ASC, id ASC
        LIMIT :limit OFFSET :offset
        """,
        **params,
        limit=page_params.page_size,
        offset=page_params.offset,
    )
    return items, int(total or 0)


def find_overlapping(
    db: Session,
    *,
    auditorium_id: int,
    block_start: datetime,
    block_end: datetime,
    cleaning: Any,
    exclude_id: int | None = None,
) -> list[int]:
    """Id các suất `scheduled` cùng phòng chiếm chỗ giao với suất mới (PRD F4.2).

    Mỗi suất chiếm phòng trong `[starts_at, ends_at + cleaning)`. Suất mới chiếm
    `[block_start, block_end)` với `block_end = ends_at + cleaning`. Hai khoảng giao nhau khi
    `cũ.starts_at < block_end` và `cũ.ends_at + cleaning > block_start`, tức là
    `cũ.ends_at > block_start - cleaning` (tính ở Python).
    """
    return sql.column(
        db,
        """
        SELECT id FROM showtimes
        WHERE auditorium_id = :auditorium_id AND status = :status AND id <> :exclude_id
          AND starts_at < :block_end AND ends_at > :earliest_end
        ORDER BY starts_at ASC
        """,
        auditorium_id=auditorium_id,
        status=ShowtimeStatus.SCHEDULED,
        exclude_id=exclude_id or 0,
        block_end=block_end,
        earliest_end=block_start - cleaning,
    )


def create(db: Session, fields: Mapping[str, Any]) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO showtimes
            (movie_id, auditorium_id, starts_at, ends_at, `format`, base_price, status,
             row_version)
        VALUES
            (:movie_id, :auditorium_id, :starts_at, :ends_at, :format, :base_price, :status, 1)
        """,
        **fields,
        status=ShowtimeStatus.SCHEDULED,
    )


def update_fields(
    db: Session, showtime_id: int, expected_row_version: int, fields: Mapping[str, Any]
) -> bool:
    return sql.update_versioned(
        db,
        table="showtimes",
        record_id=showtime_id,
        expected_row_version=expected_row_version,
        fields=fields,
        allowed_columns=_UPDATABLE,
    )


def count_upcoming_for_movie(db: Session, movie_id: int, now: datetime) -> int:
    return int(
        sql.scalar(
            db,
            """
            SELECT COUNT(*) FROM showtimes
            WHERE movie_id = :movie_id AND status = :status AND ends_at > :now
            """,
            movie_id=movie_id,
            status=ShowtimeStatus.SCHEDULED,
            now=now,
        )
        or 0
    )


def count_upcoming_for_auditoriums(
    db: Session, auditorium_ids: Sequence[int], now: datetime
) -> int:
    if not auditorium_ids:
        return 0
    placeholders, params = sql.in_params("auditorium_id", auditorium_ids)
    return int(
        sql.scalar(
            db,
            f"""
            SELECT COUNT(*) FROM showtimes
            WHERE auditorium_id IN ({placeholders}) AND status = :status AND ends_at > :now
            """,
            status=ShowtimeStatus.SCHEDULED,
            now=now,
            **params,
        )
        or 0
    )


# ---- Tồn kho ghế theo suất -------------------------------------------------------------


@dataclass(frozen=True)
class ShowtimeSeatRow:
    id: int
    seat_id: int
    status: str
    held_until: datetime | None
    price: Decimal


@dataclass(frozen=True)
class SeatStats:
    showtime_id: int
    total: int
    available: int
    price_from: Decimal | None


# Ghế `held` đã quá hạn coi như trống (PRD BR2), kể cả khi job dọn dẹp chưa chạy.
_AVAILABLE = "(status = :available OR (status = :held AND held_until < :now))"


def _status_params(now: datetime) -> dict[str, Any]:
    return {
        "available": ShowtimeSeatStatus.AVAILABLE,
        "held": ShowtimeSeatStatus.HELD,
        "now": now,
    }


def insert_seats(db: Session, showtime_id: int, seats: Sequence[Mapping[str, Any]]) -> int:
    """Mỗi phần tử `{seat_id, price}`; mọi ghế bắt đầu ở trạng thái `available`."""
    return sql.execute_many(
        db,
        """
        INSERT INTO showtime_seats (showtime_id, seat_id, status, price, row_version)
        VALUES (:showtime_id, :seat_id, :status, :price, 1)
        """,
        [
            {**seat, "showtime_id": showtime_id, "status": ShowtimeSeatStatus.AVAILABLE}
            for seat in seats
        ],
    )


def delete_seats(db: Session, showtime_id: int) -> None:
    """Chỉ dùng khi suất chưa có ghế nào bán/giữ (service kiểm trước)."""
    sql.execute(db, "DELETE FROM showtime_seats WHERE showtime_id = :id", id=showtime_id)


def list_seats(db: Session, showtime_id: int) -> list[ShowtimeSeatRow]:
    return sql.query(
        db,
        ShowtimeSeatRow,
        """
        SELECT id, seat_id, status, held_until, price FROM showtime_seats
        WHERE showtime_id = :showtime_id
        """,
        showtime_id=showtime_id,
    )


def count_taken(db: Session, showtime_id: int, now: datetime) -> int:
    """Số ghế đã bán hoặc đang được giữ (chưa hết hạn)."""
    return int(
        sql.scalar(
            db,
            """
            SELECT COUNT(*) FROM showtime_seats
            WHERE showtime_id = :showtime_id
              AND (status = :sold OR (status = :held AND held_until >= :now))
            """,
            showtime_id=showtime_id,
            sold=ShowtimeSeatStatus.SOLD,
            held=ShowtimeSeatStatus.HELD,
            now=now,
        )
        or 0
    )


def seat_stats(db: Session, showtime_ids: Sequence[int], now: datetime) -> dict[int, SeatStats]:
    """Tổng ghế, ghế còn trống và giá thấp nhất trong các ghế còn trống, theo từng suất."""
    if not showtime_ids:
        return {}
    placeholders, params = sql.in_params("showtime_id", showtime_ids)
    rows = sql.query(
        db,
        SeatStats,
        f"""
        SELECT showtime_id,
            COUNT(*) AS total,
            SUM(CASE WHEN {_AVAILABLE} THEN 1 ELSE 0 END) AS available,
            MIN(CASE WHEN {_AVAILABLE} THEN price END) AS price_from
        FROM showtime_seats
        WHERE showtime_id IN ({placeholders})
        GROUP BY showtime_id
        """,
        **params,
        **_status_params(now),
    )
    return {row.showtime_id: row for row in rows}


# ---- Bảng giá --------------------------------------------------------------------------


@dataclass(frozen=True)
class PriceRuleRow:
    id: int
    name: str
    seat_type: str | None
    day_type: str | None
    format: str | None
    time_from: time | None
    time_to: time | None
    surcharge: Decimal
    priority: int
    is_active: bool


_RULE_COLUMNS = (
    "id, name, seat_type, day_type, `format`, time_from, time_to, surcharge, priority, is_active"
)
_RULE_UPDATABLE = (
    "name",
    "seat_type",
    "day_type",
    "format",
    "time_from",
    "time_to",
    "surcharge",
    "priority",
    "is_active",
)


def list_price_rules(db: Session, *, active_only: bool) -> list[PriceRuleRow]:
    where = "WHERE is_active = 1" if active_only else ""
    return sql.query(
        db,
        PriceRuleRow,
        f"SELECT {_RULE_COLUMNS} FROM price_rules {where} ORDER BY priority DESC, id ASC",
    )


def get_price_rule(db: Session, rule_id: int) -> PriceRuleRow | None:
    return sql.query_one(
        db, PriceRuleRow, f"SELECT {_RULE_COLUMNS} FROM price_rules WHERE id = :id", id=rule_id
    )


def create_price_rule(db: Session, fields: Mapping[str, Any]) -> int:
    columns = [sql.identifier(name, _RULE_UPDATABLE) for name in fields]
    return sql.insert(
        db,
        f"""
        INSERT INTO price_rules ({", ".join(f"`{c}`" for c in columns)})
        VALUES ({", ".join(f":{c}" for c in columns)})
        """,
        **fields,
    )


def update_price_rule(db: Session, rule_id: int, fields: Mapping[str, Any]) -> None:
    """Bảng giá không có `row_version`: sửa sau không ảnh hưởng giá đã chốt (PRD F4.4)."""
    assignments = [f"`{sql.identifier(name, _RULE_UPDATABLE)}` = :{name}" for name in fields]
    assignments.append("updated_at = CURRENT_TIMESTAMP")
    sql.execute(
        db,
        f"UPDATE price_rules SET {', '.join(assignments)} WHERE id = :_id",
        **fields,
        _id=rule_id,
    )


def delete_price_rule(db: Session, rule_id: int) -> None:
    sql.execute(db, "DELETE FROM price_rules WHERE id = :id", id=rule_id)


# ---- Ngày lễ ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HolidayRow:
    day: date
    name: str


def list_holidays(db: Session, *, year: int | None = None) -> list[HolidayRow]:
    if year is None:
        return sql.query(db, HolidayRow, "SELECT day, name FROM holidays ORDER BY day ASC")
    return sql.query(
        db,
        HolidayRow,
        "SELECT day, name FROM holidays WHERE day >= :start AND day < :end ORDER BY day ASC",
        start=date(year, 1, 1),
        end=date(year + 1, 1, 1),
    )


def holidays_between(db: Session, start: date, end: date) -> set[date]:
    """Ngày lễ trong `[start, end]`."""
    rows = sql.query(
        db,
        HolidayRow,
        "SELECT day, name FROM holidays WHERE day >= :start AND day <= :end",
        start=start,
        end=end,
    )
    return {row.day for row in rows}


def holiday_exists(db: Session, day: date) -> bool:
    return sql.scalar(db, "SELECT 1 FROM holidays WHERE day = :day", day=day) is not None


def create_holiday(db: Session, day: date, name: str) -> None:
    sql.execute(db, "INSERT INTO holidays (day, name) VALUES (:day, :name)", day=day, name=name)


def delete_holiday(db: Session, day: date) -> bool:
    return sql.execute(db, "DELETE FROM holidays WHERE day = :day", day=day) == 1


# ---- Giữ / nhả ghế (task 4.2) ----------------------------------------------------------


@dataclass(frozen=True)
class ReservedSeatRow:
    id: int  # showtime_seats.id
    seat_id: int
    status: str
    held_until: datetime | None
    price: Decimal


def known_seat_ids(db: Session, showtime_id: int, seat_ids: Sequence[int]) -> set[int]:
    placeholders, params = sql.in_params("seat_id", seat_ids)
    return set(
        sql.column(
            db,
            f"""
            SELECT seat_id FROM showtime_seats
            WHERE showtime_id = :showtime_id AND seat_id IN ({placeholders})
            """,
            showtime_id=showtime_id,
            **params,
        )
    )


def hold_seats(
    db: Session,
    *,
    showtime_id: int,
    seat_ids: Sequence[int],
    reservation_id: int,
    now: datetime,
    hold_until: datetime,
) -> int:
    """Câu giữ ghế của SPEC mục 6: chỉ ghế trống hoặc đang giữ đã quá hạn mới bị lấy. Trả số
    ghế giữ được; nhỏ hơn số ghế yêu cầu thì caller rollback cả transaction."""
    placeholders, params = sql.in_params("seat_id", seat_ids)
    return sql.execute(
        db,
        f"""
        UPDATE showtime_seats
        SET status = :held, reservation_id = :reservation_id, held_until = :hold_until,
            row_version = row_version + 1
        WHERE showtime_id = :showtime_id AND seat_id IN ({placeholders})
          AND {_AVAILABLE}
        """,
        showtime_id=showtime_id,
        reservation_id=reservation_id,
        hold_until=hold_until,
        **params,
        **_status_params(now),
    )


def unavailable_seat_ids(
    db: Session, showtime_id: int, seat_ids: Sequence[int], now: datetime
) -> list[int]:
    placeholders, params = sql.in_params("seat_id", seat_ids)
    return sql.column(
        db,
        f"""
        SELECT seat_id FROM showtime_seats
        WHERE showtime_id = :showtime_id AND seat_id IN ({placeholders})
          AND NOT {_AVAILABLE}
        ORDER BY seat_id
        """,
        showtime_id=showtime_id,
        **params,
        **_status_params(now),
    )


def seats_of_reservation(db: Session, reservation_id: int) -> list[ReservedSeatRow]:
    return sql.query(
        db,
        ReservedSeatRow,
        """
        SELECT id, seat_id, status, held_until, price FROM showtime_seats
        WHERE reservation_id = :reservation_id
        ORDER BY seat_id
        """,
        reservation_id=reservation_id,
    )


def release_held_seats(db: Session, reservation_id: int) -> list[int]:
    """Nhả các ghế đơn này còn đang giữ (ghế đã bị đơn khác lấy sau khi hết hạn thì thôi)."""
    seat_ids = sql.column(
        db,
        """
        SELECT seat_id FROM showtime_seats
        WHERE reservation_id = :reservation_id AND status = :held
        ORDER BY seat_id
        """,
        reservation_id=reservation_id,
        held=ShowtimeSeatStatus.HELD,
    )
    sql.execute(
        db,
        """
        UPDATE showtime_seats
        SET status = :available, reservation_id = NULL, held_until = NULL,
            row_version = row_version + 1
        WHERE reservation_id = :reservation_id AND status = :held
        """,
        reservation_id=reservation_id,
        held=ShowtimeSeatStatus.HELD,
        available=ShowtimeSeatStatus.AVAILABLE,
    )
    return seat_ids


# ---- Bán ghế sau thanh toán (task 5.1) -------------------------------------------------


@dataclass(frozen=True)
class SoldSeatRow:
    id: int  # showtime_seats.id, vé tham chiếu cột này
    seat_id: int
    price: Decimal


def sell_held_seats(db: Session, reservation_id: int, now: datetime) -> list[SoldSeatRow]:
    """Chuyển ghế đơn đang giữ (chưa hết hạn) sang `sold` (SPEC mục 6, PRD BR3). Trả các ghế
    vừa bán; caller so với số ghế của đơn để quyết định xác nhận hay hoàn tiền."""
    rows = sql.query(
        db,
        SoldSeatRow,
        """
        SELECT id, seat_id, price FROM showtime_seats
        WHERE reservation_id = :reservation_id AND status = :held AND held_until >= :now
        ORDER BY seat_id
        """,
        reservation_id=reservation_id,
        held=ShowtimeSeatStatus.HELD,
        now=now,
    )
    sold = sql.execute(
        db,
        """
        UPDATE showtime_seats
        SET status = :sold, held_until = NULL, row_version = row_version + 1
        WHERE reservation_id = :reservation_id AND status = :held AND held_until >= :now
        """,
        reservation_id=reservation_id,
        held=ShowtimeSeatStatus.HELD,
        sold=ShowtimeSeatStatus.SOLD,
        now=now,
    )
    # Lệch số dòng (một ghế vừa bị đổi trạng thái ở nơi khác): báo không bán được, caller rollback.
    return rows if sold == len(rows) else []


def release_sold_seats(db: Session, showtime_seat_ids: Sequence[int]) -> list[int]:
    """Trả ghế đã bán về trống (vé bị hoàn/đổi) để bán lại. Trả seat_id đã trả về."""
    if not showtime_seat_ids:
        return []
    placeholders, params = sql.in_params("ss_id", showtime_seat_ids)
    seat_ids = sql.column(
        db,
        f"SELECT seat_id FROM showtime_seats WHERE id IN ({placeholders}) AND status = :sold",
        sold=ShowtimeSeatStatus.SOLD,
        **params,
    )
    sql.execute(
        db,
        f"""
        UPDATE showtime_seats
        SET status = :available, reservation_id = NULL, held_until = NULL,
            row_version = row_version + 1
        WHERE id IN ({placeholders}) AND status = :sold
        """,
        sold=ShowtimeSeatStatus.SOLD,
        available=ShowtimeSeatStatus.AVAILABLE,
        **params,
    )
    return seat_ids
