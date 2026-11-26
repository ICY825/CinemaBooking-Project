"""HTTP↔schema mapping cho báo cáo. Cần quyền `report.read` (admin)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import require_permission
from app.modules.reports import service as reports_service
from app.modules.reports.schemas import (
    GroupBy,
    OccupancyReport,
    ReconciliationReport,
    RevenueReport,
)


router = APIRouter(
    prefix="/reports",
    tags=["reports"],
    dependencies=[Depends(require_permission(PermissionCode.REPORT_READ))],
)

_FROM = Query(default=None, description="Ngày bắt đầu (giờ Việt Nam), mặc định 30 ngày trước")
_TO = Query(default=None, description="Ngày kết thúc (gồm cả ngày này), mặc định hôm nay")


def _file(content: bytes, media_type: str, filename: str) -> Response:
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/revenue", response_model=RevenueReport)
def revenue(
    group_by: GroupBy = "movie",
    date_from: date | None = _FROM,
    date_to: date | None = _TO,
    cinema_id: int | None = None,
    db: Session = Depends(get_db),
) -> RevenueReport:
    """Doanh thu = đã thu - đã hoàn (PRD F8.1), nhóm theo phim / suất / rạp / ngày."""
    return reports_service.revenue(
        db, group_by=group_by, date_from=date_from, date_to=date_to, cinema_id=cinema_id
    )


@router.get("/revenue.csv", response_class=Response)
def revenue_csv(
    group_by: GroupBy = "movie",
    date_from: date | None = _FROM,
    date_to: date | None = _TO,
    cinema_id: int | None = None,
    db: Session = Depends(get_db),
) -> Response:
    report = reports_service.revenue(
        db, group_by=group_by, date_from=date_from, date_to=date_to, cinema_id=cinema_id
    )
    return _file(
        reports_service.revenue_csv(report),
        "text/csv; charset=utf-8",
        f"doanh-thu-{group_by}-{report.date_from}-{report.date_to}.csv",
    )


@router.get("/revenue.pdf", response_class=Response)
def revenue_pdf(
    group_by: GroupBy = "movie",
    date_from: date | None = _FROM,
    date_to: date | None = _TO,
    cinema_id: int | None = None,
    db: Session = Depends(get_db),
) -> Response:
    report = reports_service.revenue(
        db, group_by=group_by, date_from=date_from, date_to=date_to, cinema_id=cinema_id
    )
    return _file(
        reports_service.revenue_pdf(report),
        "application/pdf",
        f"doanh-thu-{group_by}-{report.date_from}-{report.date_to}.pdf",
    )


@router.get("/occupancy", response_model=OccupancyReport)
def occupancy(
    date_from: date | None = _FROM,
    date_to: date | None = _TO,
    cinema_id: int | None = None,
    db: Session = Depends(get_db),
) -> OccupancyReport:
    """Tỉ lệ lấp đầy theo suất = ghế đã bán / tổng ghế (PRD F8.2), theo ngày chiếu."""
    return reports_service.occupancy(db, date_from=date_from, date_to=date_to, cinema_id=cinema_id)


@router.get("/occupancy.csv", response_class=Response)
def occupancy_csv(
    date_from: date | None = _FROM,
    date_to: date | None = _TO,
    cinema_id: int | None = None,
    db: Session = Depends(get_db),
) -> Response:
    report = reports_service.occupancy(
        db, date_from=date_from, date_to=date_to, cinema_id=cinema_id
    )
    return _file(
        reports_service.occupancy_csv(report),
        "text/csv; charset=utf-8",
        f"lap-day-{report.date_from}-{report.date_to}.csv",
    )


@router.get("/reconciliation", response_model=ReconciliationReport)
def reconciliation(
    date_from: date | None = _FROM,
    date_to: date | None = _TO,
    db: Session = Depends(get_db),
) -> ReconciliationReport:
    """Đối soát (task 5.4): giao dịch theo cổng/trạng thái, khoản hoàn, các lệch cần xử lý tay."""
    return reports_service.reconciliation(db, date_from=date_from, date_to=date_to)
