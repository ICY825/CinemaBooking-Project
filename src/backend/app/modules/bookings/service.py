"""Use case giữ ghế và đơn đặt vé (PRD F5.1–F5.3, SPEC mục 6, task 4.1–4.3).

Tạo đơn = một transaction:
1. Suất còn bán (`scheduled`, chưa bắt đầu); khách chưa vượt số đơn đang giữ ghế.
2. Ghi đơn `pending` hết hạn sau `SEAT_HOLD_MINUTES`.
3. Giữ ghế bằng một câu UPDATE có điều kiện (showtimes service); thiếu ghế -> rollback, 409.
4. Tính combo theo giá hiện hành, áp voucher (giữ một lượt dùng), chốt tạm tính/giảm/tổng.
5. Commit, rồi mới phát sự kiện ghế lên WebSocket.

Huỷ đơn và hết hạn dùng chung `_close`: đổi trạng thái có điều kiện (chỉ một luồng thắng),
nhả ghế đơn còn giữ, trả lại lượt voucher.
"""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from sqlalchemy.orm import Session

from app.common.enums import ReservationStatus, SalesChannel, SeatType, UserRole
from app.common.schemas.pagination import Page
from app.common.utils import expect
from app.common.utils.pagination import PageParams
from app.core.config import settings
from app.core.exceptions import invalid_state, permission_denied, resource_not_found
from app.middleware.error_handler import AppError
from app.modules.bookings import repository as bookings_repository
from app.modules.bookings import tickets as ticket_codes
from app.modules.bookings.repository import ReservationRow
from app.modules.bookings.schemas import (
    ComboLineOut,
    ReservationCreate,
    ReservationOut,
    ReservedSeatOut,
    ShowtimeBrief,
    TicketOut,
)
from app.modules.concessions import service as combos_service
from app.modules.invoices import service as invoices_service
from app.modules.promotions import service as vouchers_service
from app.modules.showtimes import service as showtimes_service
from app.modules.users import service as users_service
from app.modules.users.repository import UserRow


logger = logging.getLogger(__name__)

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # bỏ 0/O, 1/I dễ nhầm khi đọc


def _now() -> datetime:
    return datetime.now(UTC)


def _new_code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(10))
        if not bookings_repository.code_exists(db, code):
            return code


def reservation_limit_reached(limit: int) -> AppError:
    return AppError(
        "RESERVATION_LIMIT",
        f"Bạn đang giữ ghế ở {limit} đơn chưa thanh toán; hãy thanh toán hoặc huỷ bớt.",
        status_code=409,
        details={"max_pending": limit},
    )


# ---- Trình bày -------------------------------------------------------------------------


def _view(db: Session, reservation: ReservationRow) -> ReservationOut:
    showtime = showtimes_service.get_showtime(db, reservation.showtime_id)
    seats = showtimes_service.reserved_seats(db, reservation.showtime_id, reservation.id)
    lines = bookings_repository.combo_lines(db, [reservation.id])
    combo_names = combos_service.names_by_id(db, [line.combo_id for line in lines])
    voucher_code = (
        vouchers_service.codes_by_id(db, [reservation.voucher_id]).get(reservation.voucher_id)
        if reservation.voucher_id
        else None
    )
    by_showtime_seat = {s.showtime_seat_id: s for s in seats}
    tickets = [
        TicketOut(
            id=t.id,
            code=t.code,
            qr=ticket_codes.qr_payload(t.code),
            exchanged_from_id=t.exchanged_from_id,
            seat_id=by_showtime_seat[t.showtime_seat_id].seat_id,
            row_label=by_showtime_seat[t.showtime_seat_id].row_label,
            col_number=by_showtime_seat[t.showtime_seat_id].col_number,
            price=t.price,
            status=t.status,
        )
        for t in bookings_repository.tickets_of(db, reservation.id)
        if t.showtime_seat_id in by_showtime_seat
    ]
    seconds_left = None
    if reservation.status == ReservationStatus.PENDING and reservation.expires_at:
        seconds_left = max(0, int((reservation.expires_at - _now()).total_seconds()))
    return ReservationOut(
        id=reservation.id,
        code=reservation.code,
        status=ReservationStatus(reservation.status),
        channel=SalesChannel(reservation.channel),
        showtime=ShowtimeBrief(
            id=showtime.id,
            movie_title=showtime.movie.title,
            starts_at=showtime.starts_at,
            format=showtime.format.value,
            cinema_id=showtime.place.cinema_id,
            cinema_name=showtime.place.cinema_name,
            auditorium_name=showtime.place.auditorium_name,
        ),
        seats=[
            ReservedSeatOut(
                seat_id=s.seat_id,
                row_label=s.row_label,
                col_number=s.col_number,
                seat_type=SeatType(s.seat_type),
                price=s.price,
            )
            for s in seats
        ],
        combos=[
            ComboLineOut(
                combo_id=line.combo_id,
                name=combo_names.get(line.combo_id, ""),
                quantity=line.quantity,
                unit_price=line.unit_price,
                line_total=line.unit_price * line.quantity,
            )
            for line in lines
        ],
        voucher_code=voucher_code,
        subtotal=reservation.subtotal,
        discount=reservation.discount,
        total=reservation.total,
        expires_at=reservation.expires_at,
        seconds_left=seconds_left,
        tickets=tickets,
        created_at=reservation.created_at,
        row_version=reservation.row_version,
    )


# ---- Tạo đơn, giữ ghế ------------------------------------------------------------------


def new_reservation(
    db: Session,
    *,
    showtime_id: int,
    seat_ids: list[int],
    combos: list[tuple[int, int]],
    voucher_code: str | None,
    user_id: int | None,
    created_by_id: int | None,
    channel: SalesChannel,
    exchange_ticket_id: int | None = None,
    exchange_credit: Decimal = Decimal(0),
) -> int:
    """Tạo đơn `pending` và giữ ghế (không commit; lỗi thì đã rollback). Dùng chung cho đặt vé
    online, bán tại quầy (task 6.1) và đơn bù chênh lệch khi đổi vé (task 5.3).

    `exchange_credit`: tiền vé cũ được trừ vào đơn đổi vé (không hoàn phần dư, SPEC mục 8).
    """
    now = _now()
    showtime = showtimes_service.bookable_showtime(db, showtime_id)
    expires_at = now + timedelta(minutes=settings.SEAT_HOLD_MINUTES)
    reservation_id = bookings_repository.create(
        db,
        code=_new_code(db),
        user_id=user_id,
        created_by_id=created_by_id,
        showtime_id=showtime.id,
        channel=channel,
        expires_at=expires_at,
        exchange_ticket_id=exchange_ticket_id,
    )
    showtimes_service.hold_seats(
        db,
        showtime_id=showtime.id,
        seat_ids=sorted(seat_ids),  # cùng thứ tự khoá dòng giữa các request, ít deadlock
        reservation_id=reservation_id,
        hold_until=expires_at,
    )
    try:
        lines = combos_service.price_lines(db, combos)
        seats = showtimes_service.reserved_seats(db, showtime.id, reservation_id)
        subtotal = sum((s.price for s in seats), Decimal(0)) + sum(
            (ln.line_total for ln in lines), Decimal(0)
        )
        voucher_id: int | None = None
        discount = min(exchange_credit, subtotal)
        if voucher_code:
            voucher_id, discount = vouchers_service.redeem(db, voucher_code, subtotal)
    except AppError:
        db.rollback()  # nhả luôn ghế vừa giữ
        raise
    bookings_repository.insert_combo_lines(
        db, reservation_id, [(ln.combo_id, ln.quantity, ln.unit_price) for ln in lines]
    )
    bookings_repository.set_totals(
        db,
        reservation_id,
        subtotal=subtotal,
        discount=discount,
        total=subtotal - discount,
        voucher_id=voucher_id,
    )
    return reservation_id


def create_reservation(db: Session, *, user: UserRow, body: ReservationCreate) -> ReservationOut:
    limit = settings.MAX_PENDING_RESERVATIONS_PER_USER
    if bookings_repository.count_active_pending(db, user.id, _now()) >= limit:
        raise reservation_limit_reached(limit)
    reservation_id = new_reservation(
        db,
        showtime_id=body.showtime_id,
        seat_ids=body.seat_ids,
        combos=[(c.combo_id, c.quantity) for c in body.combos],
        voucher_code=body.voucher_code,
        user_id=user.id,
        created_by_id=None,
        channel=SalesChannel.ONLINE,
    )
    db.commit()
    showtimes_service.notify_seats(body.showtime_id, "held", sorted(body.seat_ids))
    return _view(db, expect(bookings_repository.get(db, reservation_id)))


# ---- Xem đơn ---------------------------------------------------------------------------


def _ensure_can_view(db: Session, user: UserRow, reservation: ReservationRow) -> None:
    """Chủ đơn; admin; nhân viên của rạp chiếu suất đó (PRD BR5)."""
    if reservation.user_id == user.id or user.role == UserRole.ADMIN:
        return
    if user.role == UserRole.STAFF and user.cinema_id is not None:
        place = showtimes_service.get_showtime(db, reservation.showtime_id).place
        if place.cinema_id == user.cinema_id:
            return
    raise resource_not_found("Đơn đặt vé")  # không lộ việc đơn tồn tại


def _get_visible(db: Session, user: UserRow, reservation_id: int) -> ReservationRow:
    reservation = bookings_repository.get(db, reservation_id)
    if reservation is None:
        raise resource_not_found("Đơn đặt vé")
    _ensure_can_view(db, user, reservation)
    # Đơn quá hạn mà job nền chưa kịp xử lý: đóng ngay khi có người xem.
    if (
        reservation.status == ReservationStatus.PENDING
        and reservation.expires_at is not None
        and reservation.expires_at <= _now()
    ):
        _close(db, reservation, ReservationStatus.EXPIRED)
        reservation = expect(bookings_repository.get(db, reservation_id))
    return reservation


def visible_row(db: Session, user: UserRow, reservation_id: int) -> ReservationRow:
    """Đơn mà người dùng được xem (chủ đơn, admin, nhân viên đúng rạp); không thì 404."""
    return _get_visible(db, user, reservation_id)


def get_reservation(db: Session, *, user: UserRow, reservation_id: int) -> ReservationOut:
    return _view(db, _get_visible(db, user, reservation_id))


def list_my_reservations(
    db: Session, *, user: UserRow, page_params: PageParams, status: ReservationStatus | None
) -> Page[ReservationOut]:
    expire_overdue(db)  # để trạng thái trong danh sách đúng ngay cả khi job nền chưa chạy
    items, total = bookings_repository.list_for_user(
        db, user.id, page_params, status=status.value if status else None
    )
    return Page(
        items=[_view(db, r) for r in items],
        page=page_params.page,
        page_size=page_params.page_size,
        total=total,
    )


# ---- Huỷ, hết hạn ----------------------------------------------------------------------


def close_pending(
    db: Session, reservation: ReservationRow, new_status: ReservationStatus
) -> list[int] | None:
    """Đóng đơn `pending` (không commit): đổi trạng thái có điều kiện, nhả ghế, trả lượt
    voucher. Trả ghế đã nhả; None nếu đơn đã được luồng khác xử lý trước."""
    if not bookings_repository.change_status(
        db, reservation.id, from_status=ReservationStatus.PENDING, to_status=new_status
    ):
        return None
    released = showtimes_service.release_seats(db, reservation.id)
    if reservation.voucher_id is not None:
        vouchers_service.give_back(db, reservation.voucher_id)
    return released


def _close(db: Session, reservation: ReservationRow, new_status: ReservationStatus) -> bool:
    """`close_pending` + commit + phát sự kiện ghế."""
    released = close_pending(db, reservation, new_status)
    if released is None:
        db.rollback()
        return False
    db.commit()
    showtimes_service.notify_seats(reservation.showtime_id, "available", released)
    return True


def cancel_reservation(db: Session, *, user: UserRow, reservation_id: int) -> ReservationOut:
    """Khách huỷ đơn chưa thanh toán. Đơn đã thanh toán đi theo luồng hoàn vé (task 5.3)."""
    reservation = _get_visible(db, user, reservation_id)
    if reservation.user_id != user.id and user.role != UserRole.ADMIN:
        raise permission_denied()
    if reservation.status != ReservationStatus.PENDING:
        raise invalid_state(f"Đơn đang ở trạng thái {reservation.status}, không huỷ được.")
    if not _close(db, reservation, ReservationStatus.CANCELLED):
        raise invalid_state("Đơn vừa được xử lý ở nơi khác, vui lòng tải lại.")
    return _view(db, expect(bookings_repository.get(db, reservation_id)))


def expire_overdue(db: Session, *, limit: int = 200) -> int:
    """Đóng các đơn `pending` đã quá hạn giữ ghế (job nền / Celery beat gọi định kỳ)."""
    expired = 0
    for reservation_id in bookings_repository.overdue_pending_ids(db, _now(), limit):
        reservation = bookings_repository.get(db, reservation_id)
        if reservation is not None and _close(db, reservation, ReservationStatus.EXPIRED):
            expired += 1
    if expired:
        logger.info("Đã nhả ghế của %d đơn hết hạn", expired)
    return expired


# ---- Thanh toán (task 5.1): module payments gọi, chạy trong transaction của caller -------


def reservation_for_checkout(db: Session, *, user: UserRow, reservation_id: int) -> ReservationRow:
    """Đơn của chính khách, còn `pending`, còn hạn giữ ghế, suất còn bán."""
    reservation = _get_visible(db, user, reservation_id)
    if reservation.user_id != user.id:
        raise permission_denied()
    if reservation.status != ReservationStatus.PENDING:
        raise invalid_state(f"Đơn đang ở trạng thái {reservation.status}, không thanh toán được.")
    showtimes_service.bookable_showtime(db, reservation.showtime_id)
    return reservation


def get_row(db: Session, reservation_id: int) -> ReservationRow | None:
    return bookings_repository.get(db, reservation_id)


def view(db: Session, reservation_id: int) -> ReservationOut:
    return _view(db, expect(bookings_repository.get(db, reservation_id)))


def confirm_paid(db: Session, reservation_id: int) -> list[int] | None:
    """Xác nhận đơn sau khi tiền về: `pending` -> `confirmed`, bán ghế, sinh vé. Không commit.

    Trả danh sách ghế đã bán; `None` nghĩa là không xác nhận được (đơn đã huỷ/hết hạn, hoặc
    ghế không còn giữ cho đơn) và caller phải rollback rồi hoàn tiền (PRD BR3).
    """
    reservation = bookings_repository.get(db, reservation_id)
    if reservation is None or reservation.status != ReservationStatus.PENDING:
        return None
    if reservation.expires_at is None or reservation.expires_at < _now():
        return None
    expected = showtimes_service.held_seat_count(db, reservation_id)
    if expected == 0 or not bookings_repository.change_status(
        db,
        reservation_id,
        from_status=ReservationStatus.PENDING,
        to_status=ReservationStatus.CONFIRMED,
    ):
        return None
    sold = showtimes_service.sell_seats(db, reservation_id)
    if len(sold) != expected:
        return None
    bookings_repository.insert_tickets(
        db,
        reservation_id,
        [
            (s.showtime_seat_id, ticket_codes.new_code(), s.price, paid)
            for s, paid in _paid_shares(db, reservation, sold)
        ],
        exchanged_from_id=reservation.exchange_ticket_id,
    )
    if reservation.exchange_ticket_id is not None:
        _retire_exchanged_ticket(db, reservation.exchange_ticket_id)
    invoices_service.issue(
        db,
        reservation_id=reservation_id,
        subtotal=reservation.subtotal,
        discount=reservation.discount,
        total=reservation.total,
    )
    if reservation.user_id is not None:
        users_service.add_loyalty_points(
            db, reservation.user_id, int(reservation.total // settings.LOYALTY_VND_PER_POINT)
        )
    return [s.seat_id for s in sold]


def _paid_shares(
    db: Session, reservation: ReservationRow, sold: list[showtimes_service.SoldSeat]
) -> list[tuple[showtimes_service.SoldSeat, Decimal]]:
    """Tiền khách thực trả cho từng vé: giá vé chia theo tỉ lệ `total / subtotal` của đơn (giảm
    giá phân bổ đều cho vé và combo), làm tròn xuống đến đồng. Vé đổi = tiền vé cũ + chênh lệch."""
    if reservation.exchange_ticket_id is not None:
        old = bookings_repository.get_ticket(db, reservation.exchange_ticket_id)
        credit = old.paid_amount if old else Decimal(0)
        return [(s, credit + reservation.total) for s in sold]
    if reservation.subtotal <= 0:
        return [(s, Decimal(0)) for s in sold]
    ratio = reservation.total / reservation.subtotal
    return [(s, (s.price * ratio).quantize(Decimal(1), rounding=ROUND_DOWN)) for s in sold]


def _retire_exchanged_ticket(db: Session, ticket_id: int) -> None:
    """Vé cũ của một lần đổi vé: huỷ vé và trả ghế cũ về trống (định nghĩa ở task 5.3)."""
    from app.modules.bookings import refund_service  # tránh import vòng khi nạp module

    refund_service.retire_for_exchange(db, ticket_id)


def mark_refunded(db: Session, reservation_id: int) -> list[int]:
    """Tiền đã về nhưng đơn không xác nhận được: chuyển đơn sang `refunded`, nhả ghế còn giữ,
    trả lượt voucher nếu đơn còn `pending`. Không commit. Trả các ghế đã nhả.

    Đơn đã `confirmed` (khách trả hai lần) giữ nguyên; chỉ giao dịch thừa bị hoàn.
    """
    reservation = bookings_repository.get(db, reservation_id)
    if reservation is None or reservation.status == ReservationStatus.CONFIRMED:
        return []
    if not bookings_repository.change_status(
        db, reservation_id, from_status=reservation.status, to_status=ReservationStatus.REFUNDED
    ):
        return []
    if reservation.status != ReservationStatus.PENDING:
        return []  # đơn huỷ/hết hạn đã nhả ghế và trả lượt voucher trước đó
    released = showtimes_service.release_seats(db, reservation_id)
    if reservation.voucher_id is not None:
        vouchers_service.give_back(db, reservation.voucher_id)
    return released
