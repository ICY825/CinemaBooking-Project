"""Báo cáo doanh thu, tỉ lệ lấp đầy, đối soát (PRD F8, SPEC mục 10, task 7.1, 7.3, 5.4).

- Doanh thu = tiền đã thu (giao dịch thành công, kể cả giao dịch sau đó bị hoàn toàn bộ) trừ
  tiền đã hoàn (`refunds`), theo ngày giờ Việt Nam của lúc thu/lúc hoàn.
- Nhóm theo phim / suất / rạp / ngày; khoảng ngày `[date_from, date_to]` theo giờ Việt Nam.
- Tỉ lệ lấp đầy = ghế `sold` / tổng ghế của suất, theo ngày chiếu.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.common.enums import TicketStatus
from app.core.constants import LOCAL_TZ
from app.core.exceptions import validation_error
from app.integrations.documents import pdf
from app.modules.reports import repository as reports_repository
from app.modules.reports.repository import MoneyFact
from app.modules.reports.schemas import (
    AnomalyOut,
    GroupBy,
    OccupancyReport,
    OccupancyRowOut,
    ReconciliationGroup,
    ReconciliationReport,
    RefundGroupOut,
    RevenueReport,
    RevenueRow,
)


MAX_RANGE_DAYS = 366


def _range(date_from: date | None, date_to: date | None) -> tuple[date, date, datetime, datetime]:
    today = datetime.now(LOCAL_TZ).date()
    end_day = date_to or today
    start_day = date_from or end_day - timedelta(days=29)
    if start_day > end_day:
        raise validation_error("date_from phải trước hoặc bằng date_to.")
    if (end_day - start_day).days >= MAX_RANGE_DAYS:
        raise validation_error(f"Khoảng thời gian tối đa {MAX_RANGE_DAYS} ngày.")
    start = datetime.combine(start_day, time.min, tzinfo=LOCAL_TZ).astimezone(UTC)
    end = datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=LOCAL_TZ).astimezone(UTC)
    return start_day, end_day, start, end


def _local_day(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).date().isoformat()


_KEYS: dict[str, Callable[[MoneyFact], tuple[str, str]]] = {
    "movie": lambda f: (str(f.movie_id), f.movie_title),
    "cinema": lambda f: (str(f.cinema_id), f.cinema_name),
    "showtime": lambda f: (
        str(f.showtime_id),
        f"{f.movie_title} - {f.cinema_name} - {f.starts_at.astimezone(LOCAL_TZ):%d/%m/%Y %H:%M}",
    ),
    "day": lambda f: (_local_day(f.at), _local_day(f.at)),
}


@dataclass
class _Bucket:
    label: str
    gross: Decimal = Decimal(0)
    refunded: Decimal = Decimal(0)
    reservations: set[int] = field(default_factory=set)


def revenue(
    db: Session,
    *,
    group_by: GroupBy,
    date_from: date | None,
    date_to: date | None,
    cinema_id: int | None,
) -> RevenueReport:
    start_day, end_day, start, end = _range(date_from, date_to)
    key_of = _KEYS[group_by]
    buckets: dict[str, _Bucket] = {}
    for fact in reports_repository.payments_in(db, start, end, cinema_id):
        key, label = key_of(fact)
        bucket = buckets.setdefault(key, _Bucket(label))
        bucket.gross += fact.amount
        bucket.reservations.add(fact.reservation_id)
    for fact in reports_repository.refunds_in(db, start, end, cinema_id):
        key, label = key_of(fact)
        buckets.setdefault(key, _Bucket(label)).refunded += fact.amount

    all_reservations = sorted({r for b in buckets.values() for r in b.reservations})
    valid_tickets: dict[int, int] = defaultdict(int)
    for ticket in reports_repository.tickets_of_reservations(db, all_reservations):
        if ticket.status in (TicketStatus.VALID, TicketStatus.USED):
            valid_tickets[ticket.reservation_id] += 1

    def row(key: str, bucket: _Bucket) -> RevenueRow:
        return RevenueRow(
            key=key,
            label=bucket.label,
            orders=len(bucket.reservations),
            tickets_sold=sum(valid_tickets[r] for r in bucket.reservations),
            gross=bucket.gross,
            refunded=bucket.refunded,
            net=bucket.gross - bucket.refunded,
        )

    rows = sorted((row(k, b) for k, b in buckets.items()), key=lambda r: (-r.net, r.label))
    if group_by == "day":
        rows.sort(key=lambda r: r.key)
    total = _Bucket("Tổng")
    for bucket in buckets.values():
        total.gross += bucket.gross
        total.refunded += bucket.refunded
        total.reservations |= bucket.reservations
    return RevenueReport(
        group_by=group_by,
        date_from=start_day,
        date_to=end_day,
        cinema_id=cinema_id,
        rows=rows,
        totals=row("total", total),
    )


def occupancy(
    db: Session, *, date_from: date | None, date_to: date | None, cinema_id: int | None
) -> OccupancyReport:
    start_day, end_day, start, end = _range(date_from, date_to)
    rows = reports_repository.occupancy(db, start, end, cinema_id)

    def percent(sold: int, total: int) -> float:
        return round(sold * 100 / total, 1) if total else 0.0

    total_seats = sum(r.total_seats for r in rows)
    sold_seats = sum(r.sold_seats for r in rows)
    return OccupancyReport(
        date_from=start_day,
        date_to=end_day,
        cinema_id=cinema_id,
        showtimes=[
            OccupancyRowOut(
                showtime_id=r.showtime_id,
                starts_at=r.starts_at,
                status=r.status,
                format=r.format,
                movie_title=r.movie_title,
                cinema_name=r.cinema_name,
                auditorium_name=r.auditorium_name,
                total_seats=r.total_seats,
                sold_seats=r.sold_seats,
                occupancy_percent=percent(r.sold_seats, r.total_seats),
            )
            for r in rows
        ],
        total_seats=total_seats,
        sold_seats=sold_seats,
        occupancy_percent=percent(sold_seats, total_seats),
    )


def reconciliation(
    db: Session, *, date_from: date | None, date_to: date | None
) -> ReconciliationReport:
    start_day, end_day, start, end = _range(date_from, date_to)
    stale_before = datetime.now(UTC) - timedelta(minutes=30)
    refunds = reports_repository.refund_groups(db, start, end)
    payments = reports_repository.payment_groups(db, start, end)
    return ReconciliationReport(
        date_from=start_day,
        date_to=end_day,
        payments=[
            ReconciliationGroup(
                provider=g.provider, status=g.status, count=g.count, amount=g.amount
            )
            for g in payments
        ],
        refunds=[RefundGroupOut(reason=g.reason, count=g.count, amount=g.amount) for g in refunds],
        refund_to_gateway=reports_repository.gateway_refund_total(db, start, end),
        anomalies=[
            AnomalyOut(
                kind=a.kind,
                payment_id=a.payment_id,
                reservation_id=a.reservation_id,
                amount=a.amount,
                detail=a.detail,
            )
            for a in reports_repository.anomalies(db, start, end, stale_before)
        ],
    )


# ---- Xuất file (task 7.3) --------------------------------------------------------------


def _csv(header: list[str], rows: list[list[object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(rows)
    return ("﻿" + buffer.getvalue()).encode("utf-8")  # BOM để Excel đọc đúng tiếng Việt


def revenue_csv(report: RevenueReport) -> bytes:
    rows: list[list[object]] = [
        [r.key, r.label, r.orders, r.tickets_sold, int(r.gross), int(r.refunded), int(r.net)]
        for r in [*report.rows, report.totals]
    ]
    return _csv(["key", "nhom", "so_don", "so_ve", "da_thu", "da_hoan", "doanh_thu"], rows)


def occupancy_csv(report: OccupancyReport) -> bytes:
    rows: list[list[object]] = [
        [
            r.showtime_id,
            r.starts_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
            r.movie_title,
            r.cinema_name,
            r.auditorium_name,
            r.status,
            r.sold_seats,
            r.total_seats,
            r.occupancy_percent,
        ]
        for r in report.showtimes
    ]
    return _csv(
        [
            "suat",
            "gio_chieu",
            "phim",
            "rap",
            "phong",
            "trang_thai",
            "ghe_ban",
            "tong_ghe",
            "lap_day_%",
        ],
        rows,
    )


_GROUP_LABELS = {"movie": "phim", "showtime": "suất chiếu", "cinema": "rạp", "day": "ngày"}


def revenue_pdf(report: RevenueReport) -> bytes:
    return pdf.table_pdf(
        title=f"BÁO CÁO DOANH THU THEO {_GROUP_LABELS[report.group_by].upper()}",
        subtitle=f"Từ {report.date_from:%d/%m/%Y} đến {report.date_to:%d/%m/%Y}",
        header=["Nhóm", "Đơn", "Vé", "Đã thu", "Đã hoàn", "Doanh thu"],
        rows=[
            [
                r.label,
                str(r.orders),
                str(r.tickets_sold),
                pdf.money(r.gross),
                pdf.money(r.refunded),
                pdf.money(r.net),
            ]
            for r in report.rows
        ],
        footer=[
            "Tổng",
            str(report.totals.orders),
            str(report.totals.tickets_sold),
            pdf.money(report.totals.gross),
            pdf.money(report.totals.refunded),
            pdf.money(report.totals.net),
        ],
    )
