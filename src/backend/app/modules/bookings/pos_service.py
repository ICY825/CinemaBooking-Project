"""Bán vé tại quầy (PRD F7, task 6.1): nhân viên chọn suất tại rạp mình, giữ ghế bằng cùng cơ
chế với khách online, thu tiền mặt và xác nhận ngay trong một transaction."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.common.enums import SalesChannel, UserRole
from app.common.utils import expect
from app.core.exceptions import invalid_state, resource_not_found
from app.middleware.error_handler import AppError
from app.modules.audit_logs.service import record_audit
from app.modules.bookings import repository as bookings_repository
from app.modules.bookings import service as bookings_service
from app.modules.bookings.schemas import PosSaleRequest, ReservationOut
from app.modules.payments import service as payments_service
from app.modules.showtimes import service as showtimes_service
from app.modules.users import service as users_service
from app.modules.users.repository import UserRow


def wrong_cinema(cinema_name: str) -> AppError:
    return AppError(
        "WRONG_CINEMA",
        "Suất chiếu thuộc rạp khác, nhân viên chỉ bán/soát vé tại rạp của mình.",
        status_code=403,
        details={"cinema_name": cinema_name},
    )


def sell(db: Session, *, staff: UserRow, body: PosSaleRequest, ip: str | None) -> ReservationOut:
    showtime = showtimes_service.get_showtime(db, body.showtime_id)
    if staff.role == UserRole.STAFF and staff.cinema_id != showtime.place.cinema_id:
        raise wrong_cinema(showtime.place.cinema_name)
    customer = None
    if body.customer_email:
        customer = users_service.find_by_email(db, body.customer_email)
        if customer is None:
            raise resource_not_found("Tài khoản khách hàng")

    reservation_id = bookings_service.new_reservation(
        db,
        showtime_id=body.showtime_id,
        seat_ids=body.seat_ids,
        combos=[(c.combo_id, c.quantity) for c in body.combos],
        voucher_code=body.voucher_code,
        user_id=customer.id if customer else None,
        created_by_id=staff.id,
        channel=SalesChannel.COUNTER,
    )
    reservation = expect(bookings_repository.get(db, reservation_id))
    payments_service.record_cash(db, reservation_id=reservation_id, amount=reservation.total)
    sold = bookings_service.confirm_paid(db, reservation_id)
    if sold is None:
        db.rollback()
        raise invalid_state("Không giữ được ghế, vui lòng chọn lại.")
    record_audit(
        db,
        actor_id=staff.id,
        action="pos.sale",
        entity_type="reservations",
        entity_id=reservation_id,
        after={
            "total": str(reservation.total),
            "seats": len(sold),
            "customer_id": reservation.user_id,
        },
        ip=ip,
    )
    db.commit()
    showtimes_service.notify_seats(body.showtime_id, "sold", sold)
    return bookings_service.view(db, reservation_id)
