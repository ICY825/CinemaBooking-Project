"""HTTP↔schema mapping cho suất chiếu, bảng giá và ngày lễ.

Danh sách/chi tiết suất và sơ đồ ghế theo suất là công khai; ghi cần quyền `showtime.manage`.
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.common.enums import ScreenFormat, SeatType, ShowtimeStatus
from app.common.schemas.pagination import Page
from app.common.utils.pagination import PageParams, page_params
from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import client_ip, require_permission
from app.middleware.error_handler import AppError
from app.modules.showtimes import realtime
from app.modules.showtimes import service as showtimes_service
from app.modules.showtimes.schemas import (
    HolidayIn,
    HolidayOut,
    PriceQuoteOut,
    PriceRuleCreate,
    PriceRuleOut,
    PriceRuleUpdate,
    ShowtimeCancel,
    ShowtimeCreate,
    ShowtimeOut,
    ShowtimeSeatMapOut,
    ShowtimeUpdate,
)
from app.modules.users.repository import UserRow


router = APIRouter(prefix="/showtimes", tags=["showtimes"])
price_rules_router = APIRouter(prefix="/price-rules", tags=["showtimes"])
holidays_router = APIRouter(prefix="/holidays", tags=["showtimes"])

_manager = require_permission(PermissionCode.SHOWTIME_MANAGE)


# ---- Suất chiếu ------------------------------------------------------------------------


@router.get("", response_model=Page[ShowtimeOut])
def list_showtimes(
    movie_id: int | None = None,
    cinema_id: int | None = None,
    date: date | None = Query(default=None, description="Ngày chiếu theo giờ Việt Nam"),
    format: ScreenFormat | None = None,
    status: ShowtimeStatus | None = ShowtimeStatus.SCHEDULED,
    include_past: bool = Query(default=False, description="Gồm cả suất đã bắt đầu"),
    pagination: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
) -> Page[ShowtimeOut]:
    return showtimes_service.list_showtimes(
        db,
        page_params=pagination,
        movie_id=movie_id,
        cinema_id=cinema_id,
        day=date,
        format=format,
        status=status,
        include_past=include_past,
    )


@router.get("/{showtime_id}", response_model=ShowtimeOut)
def get_showtime(showtime_id: int, db: Session = Depends(get_db)) -> ShowtimeOut:
    return showtimes_service.get_showtime(db, showtime_id)


@router.get("/{showtime_id}/seats", response_model=ShowtimeSeatMapOut)
def get_seat_map(showtime_id: int, db: Session = Depends(get_db)) -> ShowtimeSeatMapOut:
    return showtimes_service.get_seat_map(db, showtime_id)


@router.post("", response_model=ShowtimeOut, status_code=status.HTTP_201_CREATED)
def create_showtime(
    body: ShowtimeCreate,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> ShowtimeOut:
    return showtimes_service.create_showtime(
        db, actor_id=actor.id, body=body, ip=client_ip(request)
    )


@router.patch("/{showtime_id}", response_model=ShowtimeOut)
def update_showtime(
    showtime_id: int,
    body: ShowtimeUpdate,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> ShowtimeOut:
    return showtimes_service.update_showtime(
        db, actor_id=actor.id, showtime_id=showtime_id, body=body, ip=client_ip(request)
    )


@router.post("/{showtime_id}/cancel", response_model=ShowtimeOut)
def cancel_showtime(
    showtime_id: int,
    body: ShowtimeCancel,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> ShowtimeOut:
    return showtimes_service.cancel_showtime(
        db, actor_id=actor.id, showtime_id=showtime_id, body=body, ip=client_ip(request)
    )


# ---- Bảng giá --------------------------------------------------------------------------


@price_rules_router.get("", response_model=list[PriceRuleOut], dependencies=[Depends(_manager)])
def list_price_rules(db: Session = Depends(get_db)) -> list[PriceRuleOut]:
    return showtimes_service.list_price_rules(db)


@price_rules_router.get("/quote", response_model=PriceQuoteOut, dependencies=[Depends(_manager)])
def quote_price(
    base_price: Decimal = Query(ge=0, le=10_000_000),
    starts_at: AwareDatetime = Query(description="Giờ chiếu có múi giờ, ví dụ ...T19:30:00+07:00"),
    seat_type: SeatType = SeatType.STANDARD,
    format: ScreenFormat = ScreenFormat.F2D,
    db: Session = Depends(get_db),
) -> PriceQuoteOut:
    """Xem trước giá một ghế theo bảng giá hiện hành, kèm quy tắc đã áp dụng."""
    return showtimes_service.quote_price(
        db, base_price=base_price, format=format, starts_at=starts_at, seat_type=seat_type
    )


@price_rules_router.post("", response_model=PriceRuleOut, status_code=status.HTTP_201_CREATED)
def create_price_rule(
    body: PriceRuleCreate,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> PriceRuleOut:
    return showtimes_service.create_price_rule(
        db, actor_id=actor.id, body=body, ip=client_ip(request)
    )


@price_rules_router.patch("/{rule_id}", response_model=PriceRuleOut)
def update_price_rule(
    rule_id: int,
    body: PriceRuleUpdate,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> PriceRuleOut:
    return showtimes_service.update_price_rule(
        db, actor_id=actor.id, rule_id=rule_id, body=body, ip=client_ip(request)
    )


@price_rules_router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_price_rule(
    rule_id: int,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> None:
    showtimes_service.delete_price_rule(
        db, actor_id=actor.id, rule_id=rule_id, ip=client_ip(request)
    )


# ---- Ngày lễ ---------------------------------------------------------------------------


@holidays_router.get("", response_model=list[HolidayOut])
def list_holidays(
    year: int | None = Query(default=None, ge=2000, le=2100), db: Session = Depends(get_db)
) -> list[HolidayOut]:
    return showtimes_service.list_holidays(db, year=year)


@holidays_router.post("", response_model=HolidayOut, status_code=status.HTTP_201_CREATED)
def create_holiday(
    body: HolidayIn,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> HolidayOut:
    return showtimes_service.create_holiday(db, actor_id=actor.id, body=body, ip=client_ip(request))


@holidays_router.delete("/{day}", status_code=status.HTTP_204_NO_CONTENT)
def delete_holiday(
    day: date,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> None:
    showtimes_service.delete_holiday(db, actor_id=actor.id, day=day, ip=client_ip(request))


# ---- Realtime (task 4.1) ---------------------------------------------------------------

ws_router = APIRouter(tags=["showtimes"])


async def _wait_disconnect(websocket: WebSocket) -> None:
    with contextlib.suppress(WebSocketDisconnect):
        while True:
            await websocket.receive_text()  # client không cần gửi gì; chỉ để biết khi nào đóng


@ws_router.websocket("/ws/showtimes/{showtime_id}")
async def seat_updates(
    websocket: WebSocket, showtime_id: int, db: Session = Depends(get_db)
) -> None:
    """Gửi ngay ảnh chụp trạng thái ghế (`{"type": "snapshot", "seats": [...]}`), sau đó mỗi
    lần có ghế được giữ / nhả / bán thì gửi `{"type": "seats", "status", "seat_ids"}`."""
    await websocket.accept()
    try:
        seats = await run_in_threadpool(showtimes_service.seat_statuses, db, showtime_id)
    except AppError:
        await websocket.close(code=4404, reason="Suất chiếu không tồn tại")
        return
    queue = realtime.hub.subscribe(showtime_id)
    try:
        await websocket.send_json({"type": "snapshot", "showtime_id": showtime_id, "seats": seats})
        closed = asyncio.create_task(_wait_disconnect(websocket))
        while True:
            next_event = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait({next_event, closed}, return_when=asyncio.FIRST_COMPLETED)
            if closed in done:
                next_event.cancel()
                break
            await websocket.send_json(next_event.result())
    except WebSocketDisconnect:
        pass
    finally:
        realtime.hub.unsubscribe(showtime_id, queue)
