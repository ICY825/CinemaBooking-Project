"""HTTP↔schema mapping cho thanh toán.

Checkout và xem giao dịch cần đăng nhập. IPN, return URL và trang giả lập là công khai (cổng
gọi server-to-server hoặc trình duyệt khách quay về); an toàn nhờ chữ ký, không nhờ đăng nhập.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies import client_ip, get_current_user
from app.modules.bookings import notifications
from app.modules.payments import service as payments_service
from app.modules.payments.schemas import (
    CheckoutOut,
    CheckoutRequest,
    MockIpn,
    PaymentOut,
    PaymentResult,
)
from app.modules.users.repository import UserRow


router = APIRouter(tags=["payments"])


@router.post("/reservations/{reservation_id}/checkout", response_model=CheckoutOut)
def checkout(
    reservation_id: int,
    request: Request,
    background: BackgroundTasks,
    body: CheckoutRequest | None = None,
    idempotency_key: str | None = Header(default=None, max_length=64),
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CheckoutOut:
    """Tạo giao dịch thanh toán cho đơn đang giữ ghế và trả URL cổng. Gửi kèm header
    `Idempotency-Key` để bấm lại không tạo giao dịch thứ hai."""
    result = payments_service.checkout(
        db,
        user=user,
        reservation_id=reservation_id,
        provider=(body or CheckoutRequest()).provider,
        idempotency_key=idempotency_key,
        client_ip=client_ip(request),
    )
    if result.payment_url is None and result.reservation.status == "confirmed":
        notifications.queue_ticket_email(background, db, reservation_id)  # đơn 0đ
    return result


def _email_if_confirmed(background: BackgroundTasks, db: Session, result: PaymentResult) -> None:
    if result.result == "confirmed":
        notifications.queue_ticket_email(background, db, result.payment.reservation_id)


@router.get("/reservations/{reservation_id}/payments", response_model=list[PaymentOut])
def list_payments(
    reservation_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PaymentOut]:
    return payments_service.list_for_reservation(db, user=user, reservation_id=reservation_id)


# Các route tĩnh khai báo trước `/payments/{payment_id}`.


@router.post("/payments/mock/ipn", response_model=PaymentResult)
def mock_ipn(
    body: MockIpn, background: BackgroundTasks, db: Session = Depends(get_db)
) -> PaymentResult:
    """Cổng giả gửi kết quả (có chữ ký HMAC-SHA256). Gửi lặp trả `duplicate`."""
    result = payments_service.handle_mock_ipn(db, body)
    _email_if_confirmed(background, db, result)
    return result


@router.post("/payments/mock/{payment_id}/simulate", response_model=PaymentResult)
def mock_simulate(
    payment_id: int,
    background: BackgroundTasks,
    result: Literal["success", "failed"] = "success",
    db: Session = Depends(get_db),
) -> PaymentResult:
    """Giả lập khách trả tiền trên cổng (server tự ký rồi gọi IPN). Tắt ở production."""
    outcome = payments_service.simulate_mock(db, payment_id=payment_id, result=result)
    _email_if_confirmed(background, db, outcome)
    return outcome


@router.get("/payments/vnpay/ipn")
def vnpay_ipn(
    request: Request, background: BackgroundTasks, db: Session = Depends(get_db)
) -> dict[str, str]:
    """IPN của VNPay (GET, tham số `vnp_*`). Trả `{"RspCode", "Message"}` theo đặc tả VNPay."""
    response, result = payments_service.handle_vnpay_ipn(db, dict(request.query_params))
    if result is not None:
        _email_if_confirmed(background, db, result)
    return response


@router.get("/payments/vnpay/return", response_model=PaymentOut)
def vnpay_return(request: Request, db: Session = Depends(get_db)) -> PaymentOut:
    return payments_service.vnpay_return(db, dict(request.query_params))


@router.get("/payments/{payment_id}", response_model=PaymentOut)
def get_payment(
    payment_id: int,
    user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaymentOut:
    return payments_service.get_payment(db, user=user, payment_id=payment_id)
