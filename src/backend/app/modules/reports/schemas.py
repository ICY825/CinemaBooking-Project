from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.common.schemas.fields import MoneyOut


GroupBy = Literal["movie", "showtime", "cinema", "day"]


class RevenueRow(BaseModel):
    key: str
    label: str
    orders: int  # số đơn có tiền vào trong kỳ
    tickets_sold: int  # vé còn hiệu lực hoặc đã soát của các đơn đó
    gross: MoneyOut  # tiền đã thu
    refunded: MoneyOut  # tiền đã hoàn
    net: MoneyOut  # doanh thu = đã thu - đã hoàn (PRD F8.1)


class RevenueReport(BaseModel):
    group_by: GroupBy
    date_from: date
    date_to: date
    cinema_id: int | None
    rows: list[RevenueRow]
    totals: RevenueRow


class OccupancyRowOut(BaseModel):
    showtime_id: int
    starts_at: datetime
    status: str
    format: str
    movie_title: str
    cinema_name: str
    auditorium_name: str
    total_seats: int
    sold_seats: int
    occupancy_percent: float  # số ghế đã bán / tổng ghế (PRD F8.2)


class OccupancyReport(BaseModel):
    date_from: date
    date_to: date
    cinema_id: int | None
    showtimes: list[OccupancyRowOut]
    total_seats: int
    sold_seats: int
    occupancy_percent: float


class ReconciliationGroup(BaseModel):
    provider: str
    status: str
    count: int
    amount: MoneyOut


class RefundGroupOut(BaseModel):
    reason: str
    count: int
    amount: MoneyOut


class AnomalyOut(BaseModel):
    kind: str
    payment_id: int | None
    reservation_id: int
    amount: MoneyOut
    detail: str


class ReconciliationReport(BaseModel):
    """Đối soát (task 5.4): giao dịch theo cổng/trạng thái, khoản hoàn theo lý do, các lệch cần
    xử lý tay. `refund_to_gateway` = tổng tiền cần hoàn qua cổng trong kỳ."""

    date_from: date
    date_to: date
    payments: list[ReconciliationGroup]
    refunds: list[RefundGroupOut]
    refund_to_gateway: MoneyOut
    anomalies: list[AnomalyOut]
