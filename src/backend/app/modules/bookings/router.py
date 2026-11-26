"""HTTP↔schema mapping cho đơn đặt vé (giữ ghế). Cần đăng nhập."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.common.enums import ReservationStatus
from app.common.schemas.pagination import Page
from app.common.utils.pagination import PageParams, page_params
from app.core.database import get_db
from app.dependencies import get_current_user
from app.modules.bookings import service as bookings_service
from app.modules.bookings.schemas import ReservationCreate, ReservationOut
from app.modules.users.repository import UserRow


router = APIRouter(prefix="/reservations", tags=["bookings"])


@router.post("", response_model=ReservationOut, status_code=status.HTTP_201_CREATED)
def create_reservation(
    body: ReservationCreate,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReservationOut:
    """Giữ ghế 10 phút và tạo đơn chờ thanh toán. Ghế đã bị giữ/bán: 409 `SEAT_TAKEN`."""
    return bookings_service.create_reservation(db, user=user, body=body)


@router.get("", response_model=Page[ReservationOut])
def list_my_reservations(
    status: ReservationStatus | None = None,
    pagination: PageParams = Depends(page_params),
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[ReservationOut]:
    """Đơn của chính người đang đăng nhập, mới nhất trước."""
    return bookings_service.list_my_reservations(
        db, user=user, page_params=pagination, status=status
    )


@router.get("/{reservation_id}", response_model=ReservationOut)
def get_reservation(
    reservation_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReservationOut:
    return bookings_service.get_reservation(db, user=user, reservation_id=reservation_id)


@router.post("/{reservation_id}/cancel", response_model=ReservationOut)
def cancel_reservation(
    reservation_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReservationOut:
    """Huỷ đơn chưa thanh toán: nhả ghế ngay và trả lại lượt dùng voucher."""
    return bookings_service.cancel_reservation(db, user=user, reservation_id=reservation_id)
