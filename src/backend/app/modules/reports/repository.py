"""Truy vấn chỉ-đọc cho báo cáo (task 7.1, 5.4).

Ngoại lệ có chủ đích của quy tắc "mỗi bảng một module sở hữu" (ARCHITECTURE mục 5.3): module
reports chỉ SELECT, ghép nhiều bảng để tổng hợp; không bao giờ ghi. Nhóm theo ngày giờ Việt Nam
làm ở Python để SQL chạy giống nhau trên MySQL và SQLite.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.enums import PaymentStatus


_PLACE_JOIN = """
    JOIN reservations r ON r.id = {alias}.reservation_id
    JOIN showtimes s ON s.id = r.showtime_id
    JOIN movies m ON m.id = s.movie_id
    JOIN auditoriums a ON a.id = s.auditorium_id
    JOIN cinemas c ON c.id = a.cinema_id
"""
_PLACE_COLUMNS = """
    r.id AS reservation_id, s.id AS showtime_id, s.starts_at, m.id AS movie_id,
    m.title AS movie_title, c.id AS cinema_id, c.name AS cinema_name
"""


@dataclass(frozen=True)
class MoneyFact:
    """Một khoản tiền vào (giao dịch) hoặc ra (hoàn) gắn với suất/phim/rạp."""

    amount: Decimal
    at: datetime
    reservation_id: int
    showtime_id: int
    starts_at: datetime
    movie_id: int
    movie_title: str
    cinema_id: int
    cinema_name: str


def _cinema_filter(cinema_id: int | None) -> tuple[str, dict[str, Any]]:
    return ("AND c.id = :cinema_id", {"cinema_id": cinema_id}) if cinema_id else ("", {})


def payments_in(
    db: Session, start: datetime, end: datetime, cinema_id: int | None
) -> list[MoneyFact]:
    """Tiền đã thu: giao dịch `succeeded` hoặc `refunded` (đã thu rồi hoàn), `paid_at` trong kỳ."""
    extra, params = _cinema_filter(cinema_id)
    return sql.query(
        db,
        MoneyFact,
        f"""
        SELECT p.amount, p.paid_at AS at, {_PLACE_COLUMNS}
        FROM payments p {_PLACE_JOIN.format(alias="p")}
        WHERE p.status IN (:succeeded, :refunded) AND p.paid_at >= :start AND p.paid_at < :end
        {extra}
        """,
        succeeded=PaymentStatus.SUCCEEDED,
        refunded=PaymentStatus.REFUNDED,
        start=start,
        end=end,
        **params,
    )


def refunds_in(
    db: Session, start: datetime, end: datetime, cinema_id: int | None
) -> list[MoneyFact]:
    extra, params = _cinema_filter(cinema_id)
    return sql.query(
        db,
        MoneyFact,
        f"""
        SELECT f.amount, f.created_at AS at, {_PLACE_COLUMNS}
        FROM refunds f {_PLACE_JOIN.format(alias="f")}
        WHERE f.created_at >= :start AND f.created_at < :end {extra}
        """,
        start=start,
        end=end,
        **params,
    )


@dataclass(frozen=True)
class TicketFact:
    reservation_id: int
    status: str


def tickets_of_reservations(db: Session, reservation_ids: list[int]) -> list[TicketFact]:
    if not reservation_ids:
        return []
    placeholders, params = sql.in_params("rid", reservation_ids)
    return sql.query(
        db,
        TicketFact,
        f"SELECT reservation_id, status FROM tickets WHERE reservation_id IN ({placeholders})",
        **params,
    )


@dataclass(frozen=True)
class OccupancyRow:
    showtime_id: int
    starts_at: datetime
    status: str
    format: str
    movie_title: str
    cinema_id: int
    cinema_name: str
    auditorium_name: str
    total_seats: int
    sold_seats: int


def occupancy(
    db: Session, start: datetime, end: datetime, cinema_id: int | None
) -> list[OccupancyRow]:
    extra, params = _cinema_filter(cinema_id)
    return sql.query(
        db,
        OccupancyRow,
        f"""
        SELECT s.id AS showtime_id, s.starts_at, s.status, s.`format`, m.title AS movie_title,
            c.id AS cinema_id, c.name AS cinema_name, a.name AS auditorium_name,
            COUNT(ss.id) AS total_seats,
            SUM(CASE WHEN ss.status = 'sold' THEN 1 ELSE 0 END) AS sold_seats
        FROM showtimes s
        JOIN movies m ON m.id = s.movie_id
        JOIN auditoriums a ON a.id = s.auditorium_id
        JOIN cinemas c ON c.id = a.cinema_id
        JOIN showtime_seats ss ON ss.showtime_id = s.id
        WHERE s.starts_at >= :start AND s.starts_at < :end {extra}
        GROUP BY s.id, s.starts_at, s.status, s.`format`, m.title, c.id, c.name, a.name
        ORDER BY s.starts_at ASC, s.id ASC
        """,
        start=start,
        end=end,
        **params,
    )


# ---- Đối soát (task 5.4) ---------------------------------------------------------------


@dataclass(frozen=True)
class PaymentGroup:
    provider: str
    status: str
    count: int
    amount: Decimal


def payment_groups(db: Session, start: datetime, end: datetime) -> list[PaymentGroup]:
    return sql.query(
        db,
        PaymentGroup,
        """
        SELECT provider, status, COUNT(*) AS count, COALESCE(SUM(amount), 0) AS amount
        FROM payments WHERE created_at >= :start AND created_at < :end
        GROUP BY provider, status ORDER BY provider, status
        """,
        start=start,
        end=end,
    )


@dataclass(frozen=True)
class RefundGroup:
    reason: str
    count: int
    amount: Decimal


def refund_groups(db: Session, start: datetime, end: datetime) -> list[RefundGroup]:
    return sql.query(
        db,
        RefundGroup,
        """
        SELECT reason, COUNT(*) AS count, COALESCE(SUM(amount), 0) AS amount
        FROM refunds WHERE created_at >= :start AND created_at < :end
        GROUP BY reason ORDER BY reason
        """,
        start=start,
        end=end,
    )


def gateway_refund_total(db: Session, start: datetime, end: datetime) -> Decimal:
    """Tổng tiền hoàn mà giao dịch gốc không phải tiền mặt (phải hoàn qua cổng thanh toán)."""
    value = sql.scalar(
        db,
        """
        SELECT COALESCE(SUM(f.amount), 0) FROM refunds f
        LEFT JOIN payments p ON p.id = f.payment_id
        WHERE f.created_at >= :start AND f.created_at < :end
          AND (p.provider IS NULL OR p.provider <> 'cash')
        """,
        start=start,
        end=end,
    )
    return Decimal(str(value or 0))


@dataclass(frozen=True)
class Anomaly:
    kind: str
    payment_id: int | None
    reservation_id: int
    amount: Decimal
    detail: str


def anomalies(db: Session, start: datetime, end: datetime, stale_before: datetime) -> list[Anomaly]:
    """Ba loại lệch cần xử lý tay:
    - `paid_not_confirmed`: tiền đã về (`succeeded`) nhưng đơn không ở `confirmed`/`refunded`;
    - `confirmed_without_payment`: đơn `confirmed` có tiền phải thu nhưng không có giao dịch
      thành công;
    - `stale_pending_payment`: giao dịch `pending` quá lâu (cổng không gọi IPN).
    """
    rows = sql.query(
        db,
        Anomaly,
        """
        SELECT 'paid_not_confirmed' AS kind, p.id AS payment_id, r.id AS reservation_id,
            p.amount, r.status AS detail
        FROM payments p JOIN reservations r ON r.id = p.reservation_id
        WHERE p.status = 'succeeded' AND r.status NOT IN ('confirmed', 'refunded')
          AND p.created_at >= :start AND p.created_at < :end
        """,
        start=start,
        end=end,
    )
    rows += sql.query(
        db,
        Anomaly,
        """
        SELECT 'confirmed_without_payment' AS kind, NULL AS payment_id, r.id AS reservation_id,
            r.total AS amount, r.channel AS detail
        FROM reservations r
        WHERE r.status = 'confirmed' AND r.total > 0
          AND r.created_at >= :start AND r.created_at < :end
          AND NOT EXISTS (
              SELECT 1 FROM payments p WHERE p.reservation_id = r.id AND p.status = 'succeeded'
          )
        """,
        start=start,
        end=end,
    )
    rows += sql.query(
        db,
        Anomaly,
        """
        SELECT 'stale_pending_payment' AS kind, p.id AS payment_id, p.reservation_id,
            p.amount, p.provider AS detail
        FROM payments p
        WHERE p.status = 'pending' AND p.created_at < :stale_before
          AND p.created_at >= :start AND p.created_at < :end
        """,
        stale_before=stale_before,
        start=start,
        end=end,
    )
    return rows
