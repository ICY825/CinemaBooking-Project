"""Huỷ/hoàn vé theo chính sách, đổi vé, hoàn tiền khi huỷ suất (PRD F6.3, F6.4, F4.5;
SPEC mục 8; task 5.3).

Chính sách (cấu hình trong settings):

| Thời điểm so với giờ chiếu | Huỷ vé                    | Đổi vé                         |
|----------------------------|---------------------------|--------------------------------|
| ≥ REFUND_FULL_HOURS (24h)  | hoàn 100% tiền đã trả      | được (cùng phim, tối đa 1 lần) |
| ≥ REFUND_PARTIAL_HOURS (2h)| hoàn REFUND_PARTIAL_PERCENT| được                           |
| < 2h hoặc đã check-in      | không hoàn                 | không                          |

"Tiền đã trả" của vé = `tickets.paid_amount` (giá vé chia theo tỉ lệ giảm giá của đơn). Combo
không hoàn khi huỷ từng vé; chỉ hoàn khi suất bị huỷ (hoàn toàn bộ phần đơn còn lại).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal

from sqlalchemy.orm import Session

from app.common.enums import ReservationStatus, SalesChannel, TicketStatus, UserRole
from app.common.utils import expect
from app.core.config import settings
from app.core.exceptions import invalid_state, permission_denied, resource_not_found
from app.middleware.error_handler import AppError
from app.modules.audit_logs.service import record_audit
from app.modules.bookings import repository as bookings_repository
from app.modules.bookings import service as bookings_service
from app.modules.bookings.repository import ReservationRow, TicketRow
from app.modules.bookings.schemas import ReservationOut, TicketRefundOut
from app.modules.payments import service as payments_service
from app.modules.showtimes import service as showtimes_service
from app.modules.users import service as users_service
from app.modules.users.repository import UserRow


def _now() -> datetime:
    return datetime.now(UTC)


def refund_not_allowed(message: str, **details: object) -> AppError:
    return AppError("REFUND_NOT_ALLOWED", message, status_code=409, details=details or None)


def exchange_not_allowed(message: str, **details: object) -> AppError:
    return AppError("EXCHANGE_NOT_ALLOWED", message, status_code=409, details=details or None)


def _owned_ticket(db: Session, user: UserRow, ticket_id: int) -> tuple[TicketRow, ReservationRow]:
    ticket = bookings_repository.get_ticket(db, ticket_id)
    if ticket is None:
        raise resource_not_found("Vé")
    reservation = bookings_service.visible_row(db, user, ticket.reservation_id)
    if reservation.user_id != user.id and user.role != UserRole.ADMIN:
        raise permission_denied()
    return ticket, reservation


def _hours_before(db: Session, reservation: ReservationRow) -> float:
    starts_at = showtimes_service.get_showtime(db, reservation.showtime_id).starts_at
    return (starts_at - _now()).total_seconds() / 3600


def refund_percent(hours_before: float) -> int:
    if hours_before >= settings.REFUND_FULL_HOURS:
        return 100
    if hours_before >= settings.REFUND_PARTIAL_HOURS:
        return settings.REFUND_PARTIAL_PERCENT
    return 0


def _refund_amount(ticket: TicketRow, percent: int) -> Decimal:
    return (ticket.paid_amount * percent / 100).quantize(Decimal(1), rounding=ROUND_DOWN)


def _quote(db: Session, ticket: TicketRow, reservation: ReservationRow) -> TicketRefundOut:
    hours = _hours_before(db, reservation)
    percent = refund_percent(hours) if ticket.status == TicketStatus.VALID else 0
    return TicketRefundOut(
        ticket_id=ticket.id,
        ticket_status=ticket.status,
        hours_before_showtime=round(hours, 2),
        paid_amount=ticket.paid_amount,
        refund_percent=percent,
        refund_amount=_refund_amount(ticket, percent),
        refundable=percent > 0,
        exchangeable=ticket.status == TicketStatus.VALID
        and ticket.exchanged_from_id is None
        and hours >= settings.REFUND_PARTIAL_HOURS,
        reservation_status=reservation.status,
    )


def refund_quote(db: Session, *, user: UserRow, ticket_id: int) -> TicketRefundOut:
    ticket, reservation = _owned_ticket(db, user, ticket_id)
    return _quote(db, ticket, reservation)


def _close_if_empty(db: Session, reservation: ReservationRow) -> None:
    """Đơn không còn vé dùng được thì chuyển sang `refunded`."""
    if not any(
        t.status in (TicketStatus.VALID, TicketStatus.USED)
        for t in bookings_repository.tickets_of(db, reservation.id)
    ):
        bookings_repository.change_status(
            db,
            reservation.id,
            from_status=ReservationStatus.CONFIRMED,
            to_status=ReservationStatus.REFUNDED,
        )


def cancel_ticket(db: Session, *, user: UserRow, ticket_id: int, ip: str | None) -> TicketRefundOut:
    """Huỷ một vé đã mua và hoàn tiền theo chính sách; ghế được trả về để bán lại."""
    ticket, reservation = _owned_ticket(db, user, ticket_id)
    if ticket.status != TicketStatus.VALID:
        raise refund_not_allowed(f"Vé đang ở trạng thái {ticket.status}, không huỷ được.")
    quote = _quote(db, ticket, reservation)
    if not quote.refundable:
        raise refund_not_allowed(
            f"Còn dưới {settings.REFUND_PARTIAL_HOURS} giờ trước giờ chiếu, vé không được hoàn.",
            hours_before_showtime=quote.hours_before_showtime,
        )
    if not bookings_repository.change_ticket_status(
        db, ticket.id, from_status=TicketStatus.VALID, to_status=TicketStatus.REFUNDED
    ):
        db.rollback()
        raise refund_not_allowed("Vé vừa được xử lý ở nơi khác (đã soát hoặc đã huỷ).")
    released = showtimes_service.release_sold_seats(db, [ticket.showtime_seat_id])
    payments_service.record_refund(
        db,
        reservation_id=reservation.id,
        ticket_id=ticket.id,
        amount=quote.refund_amount,
        reason="ticket_cancel",
        actor_id=user.id,
    )
    if reservation.user_id is not None:
        users_service.add_loyalty_points(
            db, reservation.user_id, -int(quote.refund_amount // settings.LOYALTY_VND_PER_POINT)
        )
    _close_if_empty(db, reservation)
    record_audit(
        db,
        actor_id=user.id,
        action="ticket.refund",
        entity_type="tickets",
        entity_id=ticket.id,
        after={"refund_amount": str(quote.refund_amount), "percent": quote.refund_percent},
        ip=ip,
    )
    db.commit()
    showtimes_service.notify_seats(reservation.showtime_id, "available", released)
    after = expect(bookings_repository.get(db, reservation.id))
    return quote.model_copy(
        update={"ticket_status": TicketStatus.REFUNDED.value, "reservation_status": after.status}
    )


# ---- Đổi vé (PRD F6.4) -----------------------------------------------------------------


def exchange_ticket(
    db: Session, *, user: UserRow, ticket_id: int, showtime_id: int, seat_id: int
) -> ReservationOut:
    """Đổi vé sang suất khác của cùng phim, một ghế. Tạo đơn mới giữ ghế ở suất mới với tiền vé
    cũ được trừ vào (không hoàn phần dư). Chênh lệch = 0: xác nhận ngay; > 0: đơn `pending`,
    khách thanh toán như đơn thường — thanh toán xong vé cũ mới bị huỷ (`retire_for_exchange`)."""
    ticket, reservation = _owned_ticket(db, user, ticket_id)
    if ticket.status != TicketStatus.VALID:
        raise exchange_not_allowed(f"Vé đang ở trạng thái {ticket.status}, không đổi được.")
    if ticket.exchanged_from_id is not None:
        raise exchange_not_allowed("Vé đã được đổi một lần, không đổi tiếp được.")
    if _hours_before(db, reservation) < settings.REFUND_PARTIAL_HOURS:
        raise exchange_not_allowed(
            f"Chỉ đổi được khi còn ít nhất {settings.REFUND_PARTIAL_HOURS} giờ trước giờ chiếu."
        )
    old_show = showtimes_service.get_showtime(db, reservation.showtime_id)
    new_show = showtimes_service.get_showtime(db, showtime_id)
    if new_show.id == old_show.id or new_show.movie.id != old_show.movie.id:
        raise exchange_not_allowed("Chỉ đổi sang suất khác của cùng phim.")

    new_id = bookings_service.new_reservation(
        db,
        showtime_id=showtime_id,
        seat_ids=[seat_id],
        combos=[],
        voucher_code=None,
        user_id=reservation.user_id,
        created_by_id=user.id if user.id != reservation.user_id else None,
        channel=SalesChannel(reservation.channel),
        exchange_ticket_id=ticket.id,
        exchange_credit=ticket.paid_amount,
    )
    created = expect(bookings_repository.get(db, new_id))
    if created.total == 0:
        sold = bookings_service.confirm_paid(db, new_id)
        if sold is None:
            db.rollback()
            raise invalid_state("Không giữ được ghế ở suất mới, vui lòng thử lại.")
        db.commit()
        showtimes_service.notify_seats(showtime_id, "sold", sold)
    else:
        db.commit()
        showtimes_service.notify_seats(showtime_id, "held", [seat_id])
    return bookings_service.view(db, new_id)


def retire_for_exchange(db: Session, ticket_id: int) -> None:
    """Gọi khi đơn đổi vé được xác nhận (không commit): huỷ vé cũ, trả ghế cũ về trống."""
    ticket = bookings_repository.get_ticket(db, ticket_id)
    if ticket is None:
        return
    if bookings_repository.change_ticket_status(
        db, ticket.id, from_status=TicketStatus.VALID, to_status=TicketStatus.CANCELLED
    ):
        showtimes_service.release_sold_seats(db, [ticket.showtime_seat_id])
        old = bookings_repository.get(db, ticket.reservation_id)
        if old is not None:
            _close_if_empty(db, old)


# ---- Huỷ suất (PRD F4.5) ---------------------------------------------------------------


def refund_cancelled_showtime(db: Session, *, showtime_id: int, actor_id: int) -> dict[str, int]:
    """Khi admin huỷ suất (không commit, chạy trong transaction huỷ suất): đơn đang giữ ghế bị
    huỷ; đơn đã thanh toán được hoàn toàn bộ phần chưa hoàn (vé + combo), vé chuyển `refunded`."""
    closed = refunded = 0
    for reservation in bookings_repository.reservations_of_showtime(
        db, showtime_id, [ReservationStatus.PENDING, ReservationStatus.CONFIRMED]
    ):
        if reservation.status == ReservationStatus.PENDING:
            if (
                bookings_service.close_pending(db, reservation, ReservationStatus.CANCELLED)
                is not None
            ):
                closed += 1
            continue
        for ticket in bookings_repository.tickets_of(db, reservation.id):
            if ticket.status == TicketStatus.VALID:
                bookings_repository.change_ticket_status(
                    db, ticket.id, from_status=TicketStatus.VALID, to_status=TicketStatus.REFUNDED
                )
        remaining = reservation.total - payments_service.refunded_total(db, reservation.id)
        payments_service.record_refund(
            db,
            reservation_id=reservation.id,
            amount=remaining,
            reason="showtime_cancel",
            actor_id=actor_id,
        )
        if reservation.user_id is not None:
            users_service.add_loyalty_points(
                db, reservation.user_id, -int(remaining // settings.LOYALTY_VND_PER_POINT)
            )
        bookings_repository.change_status(
            db,
            reservation.id,
            from_status=ReservationStatus.CONFIRMED,
            to_status=ReservationStatus.REFUNDED,
        )
        refunded += 1
    return {"pending_cancelled": closed, "orders_refunded": refunded}
