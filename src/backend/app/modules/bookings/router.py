"""HTTP↔schema mapping cho đơn đặt vé (giữ ghế). Cần đăng nhập."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.common.enums import ReservationStatus
from app.common.schemas.pagination import Page
from app.common.utils.pagination import PageParams, page_params
from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import client_ip, get_current_user, require_permission
from app.modules.bookings import notifications, pos_service, refund_service, ticket_service
from app.modules.bookings import service as bookings_service
from app.modules.bookings.schemas import (
    CheckinOut,
    CheckinRequest,
    ExchangeRequest,
    InvoiceOut,
    PosSaleRequest,
    ReservationCreate,
    ReservationOut,
    TicketRefundOut,
)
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


@router.get("/{reservation_id}/tickets.pdf", response_class=Response)
def tickets_pdf(
    reservation_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """PDF vé (mỗi vé một trang, kèm mã QR) của đơn đã thanh toán."""
    filename, content = ticket_service.tickets_pdf(db, user=user, reservation_id=reservation_id)
    return _pdf(filename, content)


@router.get("/{reservation_id}/invoice", response_model=InvoiceOut)
def get_invoice(
    reservation_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvoiceOut:
    return ticket_service.get_invoice(db, user=user, reservation_id=reservation_id)


@router.get("/{reservation_id}/invoice.pdf", response_class=Response)
def invoice_pdf(
    reservation_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    filename, content = ticket_service.invoice_pdf(db, user=user, reservation_id=reservation_id)
    return _pdf(filename, content)


def _pdf(filename: str, content: bytes) -> Response:
    return Response(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


# ---- Vé (task 5.2, 5.3) ----------------------------------------------------------------

tickets_router = APIRouter(prefix="/tickets", tags=["bookings"])


@tickets_router.get("/{ticket_id}/qr.png", response_class=Response)
def ticket_qr(
    ticket_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Ảnh mã QR của vé (nội dung `CB1.<code>.<chữ ký>`)."""
    return Response(
        ticket_service.ticket_qr_png(db, user=user, ticket_id=ticket_id), media_type="image/png"
    )


@tickets_router.get("/{ticket_id}/refund-quote", response_model=TicketRefundOut)
def refund_quote(
    ticket_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TicketRefundOut:
    """Xem trước mức hoàn nếu huỷ vé bây giờ, và vé còn đổi được không."""
    return refund_service.refund_quote(db, user=user, ticket_id=ticket_id)


@tickets_router.post("/{ticket_id}/cancel", response_model=TicketRefundOut)
def cancel_ticket(
    ticket_id: int,
    request: Request,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TicketRefundOut:
    """Huỷ vé đã mua, hoàn tiền theo chính sách (≥24h: 100%, 2–24h: 70%, <2h: không hoàn)."""
    return refund_service.cancel_ticket(db, user=user, ticket_id=ticket_id, ip=client_ip(request))


@tickets_router.post("/{ticket_id}/exchange", response_model=ReservationOut)
def exchange_ticket(
    ticket_id: int,
    body: ExchangeRequest,
    background: BackgroundTasks,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReservationOut:
    """Đổi vé sang suất khác của cùng phim (tối đa 1 lần, còn ≥2h). Chênh lệch = 0 thì xác nhận
    ngay; > 0 thì trả đơn `pending`, khách gọi checkout cho đơn đó để trả phần chênh lệch."""
    result = refund_service.exchange_ticket(
        db, user=user, ticket_id=ticket_id, showtime_id=body.showtime_id, seat_id=body.seat_id
    )
    if result.status == ReservationStatus.CONFIRMED:
        notifications.queue_ticket_email(background, db, result.id)
    return result


# ---- Soát vé, bán tại quầy (task 6.1, 6.2) ---------------------------------------------

staff_router = APIRouter(tags=["staff"])


@staff_router.post("/checkin", response_model=CheckinOut)
def check_in(
    body: CheckinRequest,
    staff: UserRow = Depends(require_permission(PermissionCode.TICKET_CHECKIN)),
    db: Session = Depends(get_db),
) -> CheckinOut:
    """Quét QR tại cửa phòng chiếu: đúng rạp của nhân viên, trong khoảng 30 phút trước đến 15
    phút sau giờ chiếu, mỗi vé một lần."""
    return ticket_service.check_in(db, staff=staff, qr=body.qr)


@staff_router.post("/pos/sales", response_model=ReservationOut, status_code=status.HTTP_201_CREATED)
def pos_sale(
    body: PosSaleRequest,
    request: Request,
    background: BackgroundTasks,
    staff: UserRow = Depends(require_permission(PermissionCode.POS_SELL)),
    db: Session = Depends(get_db),
) -> ReservationOut:
    """Bán vé tại quầy, thu tiền mặt, xác nhận ngay. Gắn `customer_email` để khách tích điểm."""
    result = pos_service.sell(db, staff=staff, body=body, ip=client_ip(request))
    notifications.queue_ticket_email(background, db, result.id)
    return result
