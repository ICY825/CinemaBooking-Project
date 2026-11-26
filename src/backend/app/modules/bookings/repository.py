"""Truy vấn bảng `reservations`, `reservation_combos` (sau này `tickets`). Chủ sở hữu: module
bookings. SQL tay + dataclass (ADR-003)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.enums import ReservationStatus, TicketStatus
from app.common.utils.pagination import PageParams


@dataclass(frozen=True)
class ReservationRow:
    id: int
    code: str
    user_id: int | None
    created_by_id: int | None
    showtime_id: int
    channel: str
    status: str
    expires_at: datetime | None
    subtotal: Decimal
    discount: Decimal
    total: Decimal
    voucher_id: int | None
    exchange_ticket_id: int | None
    row_version: int
    created_at: datetime
    updated_at: datetime


_COLUMNS = """
    id, code, user_id, created_by_id, showtime_id, channel, status, expires_at, subtotal,
    discount, total, voucher_id, exchange_ticket_id, row_version, created_at, updated_at
"""


def get(db: Session, reservation_id: int) -> ReservationRow | None:
    return sql.query_one(
        db, ReservationRow, f"SELECT {_COLUMNS} FROM reservations WHERE id = :id", id=reservation_id
    )


def code_exists(db: Session, code: str) -> bool:
    return sql.scalar(db, "SELECT 1 FROM reservations WHERE code = :code", code=code) is not None


def list_for_user(
    db: Session, user_id: int, page_params: PageParams, *, status: str | None
) -> tuple[list[ReservationRow], int]:
    clauses = ["user_id = :user_id"]
    params: dict[str, Any] = {"user_id": user_id}
    if status:
        clauses.append("status = :status")
        params["status"] = status
    where = sql.where(clauses)
    total = sql.scalar(db, f"SELECT COUNT(*) FROM reservations {where}", **params)
    items = sql.query(
        db,
        ReservationRow,
        f"""
        SELECT {_COLUMNS} FROM reservations {where}
        ORDER BY created_at DESC, id DESC
        LIMIT :limit OFFSET :offset
        """,
        **params,
        limit=page_params.page_size,
        offset=page_params.offset,
    )
    return items, int(total or 0)


def count_active_pending(db: Session, user_id: int, now: datetime) -> int:
    return int(
        sql.scalar(
            db,
            """
            SELECT COUNT(*) FROM reservations
            WHERE user_id = :user_id AND status = :pending AND expires_at > :now
            """,
            user_id=user_id,
            pending=ReservationStatus.PENDING,
            now=now,
        )
        or 0
    )


def create(
    db: Session,
    *,
    code: str,
    user_id: int | None,
    created_by_id: int | None,
    showtime_id: int,
    channel: str,
    expires_at: datetime,
    exchange_ticket_id: int | None = None,
) -> int:
    return sql.insert(
        db,
        """
        INSERT INTO reservations
            (code, user_id, created_by_id, showtime_id, channel, status, expires_at,
             subtotal, discount, total, exchange_ticket_id, row_version)
        VALUES
            (:code, :user_id, :created_by_id, :showtime_id, :channel, :status, :expires_at,
             0, 0, 0, :exchange_ticket_id, 1)
        """,
        exchange_ticket_id=exchange_ticket_id,
        code=code,
        user_id=user_id,
        created_by_id=created_by_id,
        showtime_id=showtime_id,
        channel=channel,
        status=ReservationStatus.PENDING,
        expires_at=expires_at,
    )


def set_totals(
    db: Session,
    reservation_id: int,
    *,
    subtotal: Decimal,
    discount: Decimal,
    total: Decimal,
    voucher_id: int | None,
) -> None:
    sql.execute(
        db,
        """
        UPDATE reservations
        SET subtotal = :subtotal, discount = :discount, total = :total, voucher_id = :voucher_id,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :id
        """,
        id=reservation_id,
        subtotal=subtotal,
        discount=discount,
        total=total,
        voucher_id=voucher_id,
    )


def change_status(db: Session, reservation_id: int, *, from_status: str, to_status: str) -> bool:
    """Đổi trạng thái có điều kiện: hai luồng (khách huỷ, job hết hạn) cùng xử lý một đơn thì
    chỉ một luồng thắng."""
    return (
        sql.execute(
            db,
            """
            UPDATE reservations
            SET status = :to_status, row_version = row_version + 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND status = :from_status
            """,
            id=reservation_id,
            from_status=from_status,
            to_status=to_status,
        )
        == 1
    )


def overdue_pending_ids(db: Session, now: datetime, limit: int) -> list[int]:
    return sql.column(
        db,
        """
        SELECT id FROM reservations
        WHERE status = :pending AND expires_at <= :now
        ORDER BY expires_at ASC
        LIMIT :limit
        """,
        pending=ReservationStatus.PENDING,
        now=now,
        limit=limit,
    )


# ---- Combo kèm đơn ---------------------------------------------------------------------


@dataclass(frozen=True)
class ComboLineRow:
    reservation_id: int
    combo_id: int
    quantity: int
    unit_price: Decimal


def insert_combo_lines(
    db: Session, reservation_id: int, lines: Sequence[tuple[int, int, Decimal]]
) -> None:
    """`lines` = [(combo_id, quantity, unit_price)]."""
    sql.execute_many(
        db,
        """
        INSERT INTO reservation_combos (reservation_id, combo_id, quantity, unit_price)
        VALUES (:reservation_id, :combo_id, :quantity, :unit_price)
        """,
        [
            {"reservation_id": reservation_id, "combo_id": c, "quantity": q, "unit_price": p}
            for c, q, p in lines
        ],
    )


def combo_lines(db: Session, reservation_ids: Sequence[int]) -> list[ComboLineRow]:
    if not reservation_ids:
        return []
    placeholders, params = sql.in_params("reservation_id", reservation_ids)
    return sql.query(
        db,
        ComboLineRow,
        f"""
        SELECT reservation_id, combo_id, quantity, unit_price FROM reservation_combos
        WHERE reservation_id IN ({placeholders})
        ORDER BY id
        """,
        **params,
    )


# ---- Vé (task 5.1–5.2) -----------------------------------------------------------------


@dataclass(frozen=True)
class TicketRow:
    id: int
    reservation_id: int
    showtime_seat_id: int
    code: str
    price: Decimal
    paid_amount: Decimal
    status: str
    checked_in_at: datetime | None
    exchanged_from_id: int | None


_TICKET_COLUMNS = (
    "id, reservation_id, showtime_seat_id, code, price, paid_amount, status, checked_in_at, "
    "exchanged_from_id"
)


def insert_tickets(
    db: Session,
    reservation_id: int,
    tickets: Sequence[tuple[int, str, Decimal, Decimal]],
    *,
    exchanged_from_id: int | None = None,
) -> None:
    """`tickets` = [(showtime_seat_id, code, price, paid_amount)]."""
    sql.execute_many(
        db,
        """
        INSERT INTO tickets
            (reservation_id, showtime_seat_id, code, price, paid_amount, status, exchanged_from_id)
        VALUES
            (:reservation_id, :showtime_seat_id, :code, :price, :paid_amount, :status,
             :exchanged_from_id)
        """,
        [
            {
                "reservation_id": reservation_id,
                "showtime_seat_id": seat,
                "code": code,
                "price": price,
                "paid_amount": paid,
                "status": TicketStatus.VALID,
                "exchanged_from_id": exchanged_from_id,
            }
            for seat, code, price, paid in tickets
        ],
    )


def tickets_of(db: Session, reservation_id: int) -> list[TicketRow]:
    return sql.query(
        db,
        TicketRow,
        f"SELECT {_TICKET_COLUMNS} FROM tickets WHERE reservation_id = :rid ORDER BY id",
        rid=reservation_id,
    )


def get_ticket(db: Session, ticket_id: int) -> TicketRow | None:
    return sql.query_one(
        db, TicketRow, f"SELECT {_TICKET_COLUMNS} FROM tickets WHERE id = :id", id=ticket_id
    )


def get_ticket_by_code(db: Session, code: str) -> TicketRow | None:
    return sql.query_one(
        db, TicketRow, f"SELECT {_TICKET_COLUMNS} FROM tickets WHERE code = :code", code=code
    )


def check_in_ticket(db: Session, ticket_id: int, *, staff_id: int, now: datetime) -> bool:
    """SPEC mục 8: câu UPDATE có điều kiện `status = 'valid'` nên một vé không check-in hai lần."""
    return (
        sql.execute(
            db,
            """
            UPDATE tickets
            SET status = :used, checked_in_at = :now, checked_in_by_id = :staff_id,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND status = :valid
            """,
            id=ticket_id,
            used=TicketStatus.USED,
            valid=TicketStatus.VALID,
            now=now,
            staff_id=staff_id,
        )
        == 1
    )


def change_ticket_status(db: Session, ticket_id: int, *, from_status: str, to_status: str) -> bool:
    return (
        sql.execute(
            db,
            """
            UPDATE tickets SET status = :to_status, updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND status = :from_status
            """,
            id=ticket_id,
            from_status=from_status,
            to_status=to_status,
        )
        == 1
    )


def reservations_of_showtime(
    db: Session, showtime_id: int, statuses: Sequence[str]
) -> list[ReservationRow]:
    placeholders, params = sql.in_params("status", statuses)
    return sql.query(
        db,
        ReservationRow,
        f"""
        SELECT {_COLUMNS} FROM reservations
        WHERE showtime_id = :showtime_id AND status IN ({placeholders})
        ORDER BY id
        """,
        showtime_id=showtime_id,
        **params,
    )
