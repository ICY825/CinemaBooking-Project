"""Vé sau khi đơn được xác nhận: PDF vé, ảnh QR, hoá đơn, email vé (task 5.2) và check-in tại
cửa phòng chiếu (task 6.2). PDF dựng khi tải, không lưu file."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.common.enums import ReservationStatus, SeatType, ShowtimeStatus, TicketStatus, UserRole
from app.core.config import settings
from app.core.exceptions import invalid_state, resource_not_found
from app.integrations.documents import pdf
from app.integrations.documents.qr import qr_png
from app.integrations.email.service import Attachment
from app.middleware.error_handler import AppError
from app.modules.bookings import repository as bookings_repository
from app.modules.bookings import service as bookings_service
from app.modules.bookings import tickets
from app.modules.bookings.repository import ReservationRow, TicketRow
from app.modules.bookings.schemas import CheckinOut, InvoiceLineOut, InvoiceOut
from app.modules.concessions import service as combos_service
from app.modules.invoices import service as invoices_service
from app.modules.showtimes import service as showtimes_service
from app.modules.showtimes.schemas import ShowtimeOut
from app.modules.users import service as users_service
from app.modules.users.repository import UserRow


SEAT_TYPE_LABELS = {"standard": "Thường", "vip": "VIP", "couple": "Đôi"}


def _now() -> datetime:
    return datetime.now(UTC)


def _confirmed(db: Session, user: UserRow, reservation_id: int) -> ReservationRow:
    reservation = bookings_service.visible_row(db, user, reservation_id)
    if reservation.status != ReservationStatus.CONFIRMED:
        raise invalid_state("Đơn chưa thanh toán nên chưa có vé/hoá đơn.")
    return reservation


def _booking_doc(db: Session, reservation: ReservationRow) -> tuple[pdf.BookingDoc, ShowtimeOut]:
    showtime = showtimes_service.get_showtime(db, reservation.showtime_id)
    customer = None
    if reservation.user_id is not None:
        user = users_service.get_user_row(db, reservation.user_id)
        customer = user.full_name if user else None
    doc = pdf.BookingDoc(
        reservation_code=reservation.code,
        movie_title=showtime.movie.title,
        age_rating=showtime.movie.age_rating,
        cinema_name=showtime.place.cinema_name,
        auditorium_name=showtime.place.auditorium_name,
        starts_at=showtime.starts_at,
        format=showtime.format.value,
        customer=customer,
    )
    return doc, showtime


def _ticket_docs(db: Session, reservation: ReservationRow) -> list[pdf.TicketDoc]:
    seats = {
        s.showtime_seat_id: s
        for s in showtimes_service.reserved_seats(db, reservation.showtime_id, reservation.id)
    }
    return [
        pdf.TicketDoc(
            qr_payload=tickets.qr_payload(t.code),
            seat_label=f"{seats[t.showtime_seat_id].row_label}{seats[t.showtime_seat_id].col_number}",
            seat_type=SEAT_TYPE_LABELS.get(seats[t.showtime_seat_id].seat_type, "Thường"),
            price=t.price,
        )
        for t in bookings_repository.tickets_of(db, reservation.id)
        if t.status in (TicketStatus.VALID, TicketStatus.USED) and t.showtime_seat_id in seats
    ]


def tickets_pdf(db: Session, *, user: UserRow, reservation_id: int) -> tuple[str, bytes]:
    reservation = _confirmed(db, user, reservation_id)
    booking, _ = _booking_doc(db, reservation)
    docs = _ticket_docs(db, reservation)
    if not docs:
        raise invalid_state("Đơn không còn vé hợp lệ.")
    return f"ve-{reservation.code}.pdf", pdf.tickets_pdf(booking, docs)


def ticket_qr_png(db: Session, *, user: UserRow, ticket_id: int) -> bytes:
    ticket = bookings_repository.get_ticket(db, ticket_id)
    if ticket is None:
        raise resource_not_found("Vé")
    bookings_service.visible_row(db, user, ticket.reservation_id)  # kiểm quyền xem đơn
    return qr_png(tickets.qr_payload(ticket.code))


# ---- Hoá đơn ---------------------------------------------------------------------------


def _invoice_lines(db: Session, reservation: ReservationRow) -> list[pdf.InvoiceLine]:
    """Vé gộp theo loại ghế và giá; combo theo giá chốt. Vé đã hoàn vẫn có trên hoá đơn gốc."""
    seats = {
        s.showtime_seat_id: s
        for s in showtimes_service.reserved_seats(db, reservation.showtime_id, reservation.id)
    }
    grouped: dict[tuple[str, object], int] = {}
    for t in bookings_repository.tickets_of(db, reservation.id):
        seat = seats.get(t.showtime_seat_id)
        label = SEAT_TYPE_LABELS.get(seat.seat_type if seat else "standard", "Thường")
        key = (f"Vé ghế {label}", t.price)
        grouped[key] = grouped.get(key, 0) + 1
    lines = [pdf.InvoiceLine(desc, qty, price) for (desc, price), qty in grouped.items()]  # type: ignore[arg-type]
    combo_lines = bookings_repository.combo_lines(db, [reservation.id])
    names = combos_service.names_by_id(db, [c.combo_id for c in combo_lines])
    lines += [
        pdf.InvoiceLine(names.get(c.combo_id, "Combo"), c.quantity, c.unit_price)
        for c in combo_lines
    ]
    return lines


def _invoice(db: Session, reservation: ReservationRow) -> tuple[InvoiceOut, pdf.InvoiceDoc]:
    invoice = invoices_service.get(db, reservation.id)
    if invoice is None:
        raise resource_not_found("Hoá đơn")
    lines = _invoice_lines(db, reservation)
    booking, _ = _booking_doc(db, reservation)
    out = InvoiceOut(
        number=invoice.number,
        reservation_id=reservation.id,
        issued_at=invoice.created_at,
        lines=[
            InvoiceLineOut(
                description=ln.description,
                quantity=ln.quantity,
                unit_price=ln.unit_price,
                amount=ln.amount,
            )
            for ln in lines
        ],
        subtotal=invoice.subtotal,
        discount=invoice.discount,
        vat_rate_percent=settings.VAT_RATE_PERCENT,
        vat=invoice.vat,
        total=invoice.total,
    )
    doc = pdf.InvoiceDoc(
        number=invoice.number,
        issued_at=invoice.created_at,
        booking=booking,
        lines=lines,
        subtotal=invoice.subtotal,
        discount=invoice.discount,
        vat=invoice.vat,
        total=invoice.total,
        vat_rate_percent=settings.VAT_RATE_PERCENT,
    )
    return out, doc


def get_invoice(db: Session, *, user: UserRow, reservation_id: int) -> InvoiceOut:
    return _invoice(db, _confirmed_or_refunded(db, user, reservation_id))[0]


def invoice_pdf(db: Session, *, user: UserRow, reservation_id: int) -> tuple[str, bytes]:
    reservation = _confirmed_or_refunded(db, user, reservation_id)
    out, doc = _invoice(db, reservation)
    return f"hoa-don-{out.number}.pdf", pdf.invoice_pdf(doc)


def _confirmed_or_refunded(db: Session, user: UserRow, reservation_id: int) -> ReservationRow:
    """Hoá đơn vẫn xem được sau khi hoàn vé (đối chiếu)."""
    reservation = bookings_service.visible_row(db, user, reservation_id)
    if invoices_service.get(db, reservation_id) is None:
        raise invalid_state("Đơn chưa thanh toán nên chưa có hoá đơn.")
    return reservation


# ---- Email vé --------------------------------------------------------------------------


def ticket_email(db: Session, reservation_id: int) -> tuple[str, str, str, list[Attachment]] | None:
    """Dựng email vé (người nhận, tiêu đề, nội dung, đính kèm PDF vé + hoá đơn) cho đơn vừa xác
    nhận. Trả None nếu đơn không gắn tài khoản (khách lẻ tại quầy). Router gửi trong background."""
    reservation = bookings_repository.get(db, reservation_id)
    if reservation is None or reservation.user_id is None:
        return None
    user = users_service.get_user_row(db, reservation.user_id)
    if user is None:
        return None
    booking, _ = _booking_doc(db, reservation)
    docs = _ticket_docs(db, reservation)
    attachments: list[Attachment] = [
        (f"ve-{reservation.code}.pdf", pdf.tickets_pdf(booking, docs), "application/pdf")
    ]
    if invoices_service.get(db, reservation_id) is not None:
        _, invoice_doc = _invoice(db, reservation)
        attachments.append(
            (f"hoa-don-{invoice_doc.number}.pdf", pdf.invoice_pdf(invoice_doc), "application/pdf")
        )
    seats = ", ".join(d.seat_label for d in docs)
    body = (
        f"Chào {user.full_name},\n\n"
        f"Đơn {reservation.code} đã thanh toán thành công.\n"
        f"Phim: {booking.movie_title}\n"
        f"Suất: {pdf.local_time(booking.starts_at)} tại {booking.cinema_name}, "
        f"{booking.auditorium_name}\n"
        f"Ghế: {seats}\n"
        f"Tổng tiền: {pdf.money(reservation.total)}\n\n"
        "Vé (kèm mã QR) và hoá đơn nằm trong file đính kèm.\n"
        "Vui lòng xuất trình mã QR tại cửa phòng chiếu.\n"
    )
    return user.email, f"Vé xem phim - đơn {reservation.code}", body, attachments


# ---- Check-in (task 6.2) ---------------------------------------------------------------


def _checkin_error(code: str, message: str, status_code: int = 409, **details: object) -> AppError:
    return AppError(code, message, status_code=status_code, details=details or None)


def check_in(db: Session, *, staff: UserRow, qr: str) -> CheckinOut:
    """Soát vé tại cửa phòng chiếu (PRD F6.2, SPEC mục 8)."""
    code = tickets.parse_qr(qr)
    ticket: TicketRow | None = bookings_repository.get_ticket_by_code(db, code) if code else None
    if ticket is None:
        raise _checkin_error("TICKET_INVALID", "Mã QR không hợp lệ hoặc vé không tồn tại.", 422)
    reservation = bookings_repository.get(db, ticket.reservation_id)
    if reservation is None:
        raise _checkin_error("TICKET_INVALID", "Vé không tồn tại.", 422)
    showtime = showtimes_service.get_showtime(db, reservation.showtime_id)

    if staff.role == UserRole.STAFF and staff.cinema_id != showtime.place.cinema_id:
        raise _checkin_error(
            "WRONG_CINEMA",
            "Vé thuộc rạp khác, không soát tại rạp này.",
            403,
            cinema_name=showtime.place.cinema_name,
        )
    if ticket.status == TicketStatus.USED:
        raise _checkin_error(
            "TICKET_ALREADY_USED",
            "Vé đã được soát trước đó.",
            checked_in_at=ticket.checked_in_at.isoformat() if ticket.checked_in_at else None,
        )
    if ticket.status != TicketStatus.VALID or showtime.status == ShowtimeStatus.CANCELLED:
        raise _checkin_error("TICKET_INVALID", f"Vé không còn hiệu lực ({ticket.status}).", 409)

    now = _now()
    opens = showtime.starts_at - timedelta(minutes=settings.CHECKIN_OPENS_MINUTES_BEFORE)
    closes = showtime.starts_at + timedelta(minutes=settings.CHECKIN_CLOSES_MINUTES_AFTER)
    if not opens <= now <= closes:
        raise _checkin_error(
            "CHECKIN_WINDOW",
            "Chưa tới hoặc đã quá giờ soát vé của suất này.",
            opens_at=opens.isoformat(),
            closes_at=closes.isoformat(),
        )
    if not bookings_repository.check_in_ticket(db, ticket.id, staff_id=staff.id, now=now):
        db.rollback()  # hai cửa quét cùng lúc: luồng kia đã soát trước
        raise _checkin_error("TICKET_ALREADY_USED", "Vé đã được soát trước đó.")
    db.commit()

    seat = next(
        s
        for s in showtimes_service.reserved_seats(db, reservation.showtime_id, reservation.id)
        if s.showtime_seat_id == ticket.showtime_seat_id
    )
    return CheckinOut(
        ticket_id=ticket.id,
        status=TicketStatus.USED.value,
        checked_in_at=now,
        seat_label=f"{seat.row_label}{seat.col_number}",
        seat_type=SeatType(seat.seat_type),
        movie_title=showtime.movie.title,
        cinema_name=showtime.place.cinema_name,
        auditorium_name=showtime.place.auditorium_name,
        starts_at=showtime.starts_at,
    )
