"""HTTP↔schema mapping cho rạp, phòng chiếu và sơ đồ ghế.

Đọc công khai (trang chọn rạp/ghế của khách); ghi cần quyền `catalog.manage`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import client_ip, require_permission
from app.modules.cinemas import service as cinemas_service
from app.modules.cinemas.schemas import (
    AuditoriumCreate,
    AuditoriumOut,
    AuditoriumUpdate,
    CinemaCreate,
    CinemaDetail,
    CinemaOut,
    CinemaUpdate,
    SeatMapOut,
    SeatMapUpdate,
)
from app.modules.users.repository import UserRow


router = APIRouter(prefix="/cinemas", tags=["cinemas"])
auditoriums_router = APIRouter(prefix="/auditoriums", tags=["cinemas"])

_catalog_admin = require_permission(PermissionCode.CATALOG_MANAGE)


# ---- Rạp -------------------------------------------------------------------------------


@router.get("", response_model=list[CinemaOut])
def list_cinemas(
    city: str | None = Query(default=None, max_length=60),
    db: Session = Depends(get_db),
) -> list[CinemaOut]:
    return cinemas_service.list_cinemas(db, city=city)


@router.get("/{cinema_id}", response_model=CinemaDetail)
def get_cinema(cinema_id: int, db: Session = Depends(get_db)) -> CinemaDetail:
    return cinemas_service.get_cinema(db, cinema_id)


@router.post("", response_model=CinemaOut, status_code=status.HTTP_201_CREATED)
def create_cinema(
    body: CinemaCreate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> CinemaOut:
    return cinemas_service.create_cinema(db, actor_id=actor.id, body=body, ip=client_ip(request))


@router.patch("/{cinema_id}", response_model=CinemaOut)
def update_cinema(
    cinema_id: int,
    body: CinemaUpdate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> CinemaOut:
    return cinemas_service.update_cinema(
        db, actor_id=actor.id, cinema_id=cinema_id, body=body, ip=client_ip(request)
    )


@router.delete("/{cinema_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cinema(
    cinema_id: int,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> None:
    cinemas_service.delete_cinema(db, actor_id=actor.id, cinema_id=cinema_id, ip=client_ip(request))


@router.get("/{cinema_id}/auditoriums", response_model=list[AuditoriumOut])
def list_auditoriums(cinema_id: int, db: Session = Depends(get_db)) -> list[AuditoriumOut]:
    return cinemas_service.list_auditoriums(db, cinema_id)


@router.post(
    "/{cinema_id}/auditoriums", response_model=AuditoriumOut, status_code=status.HTTP_201_CREATED
)
def create_auditorium(
    cinema_id: int,
    body: AuditoriumCreate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> AuditoriumOut:
    return cinemas_service.create_auditorium(
        db, actor_id=actor.id, cinema_id=cinema_id, body=body, ip=client_ip(request)
    )


# ---- Phòng chiếu và sơ đồ ghế ----------------------------------------------------------


@auditoriums_router.get("/{auditorium_id}", response_model=AuditoriumOut)
def get_auditorium(auditorium_id: int, db: Session = Depends(get_db)) -> AuditoriumOut:
    return cinemas_service.get_auditorium(db, auditorium_id)


@auditoriums_router.patch("/{auditorium_id}", response_model=AuditoriumOut)
def update_auditorium(
    auditorium_id: int,
    body: AuditoriumUpdate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> AuditoriumOut:
    return cinemas_service.update_auditorium(
        db, actor_id=actor.id, auditorium_id=auditorium_id, body=body, ip=client_ip(request)
    )


@auditoriums_router.delete("/{auditorium_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_auditorium(
    auditorium_id: int,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> None:
    cinemas_service.delete_auditorium(
        db, actor_id=actor.id, auditorium_id=auditorium_id, ip=client_ip(request)
    )


@auditoriums_router.get("/{auditorium_id}/seat-map", response_model=SeatMapOut)
def get_seat_map(auditorium_id: int, db: Session = Depends(get_db)) -> SeatMapOut:
    return cinemas_service.get_seat_map(db, auditorium_id)


@auditoriums_router.put("/{auditorium_id}/seats", response_model=SeatMapOut)
def replace_seat_map(
    auditorium_id: int,
    body: SeatMapUpdate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> SeatMapOut:
    """Lưu template sơ đồ ghế: gửi `seats` (danh sách tường minh) hoặc `layout` (sinh tự động)."""
    return cinemas_service.replace_seat_map(
        db, actor_id=actor.id, auditorium_id=auditorium_id, body=body, ip=client_ip(request)
    )
