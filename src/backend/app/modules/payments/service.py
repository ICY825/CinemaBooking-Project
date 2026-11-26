"""Use case thanh toán (PRD F5.4, SPEC mục 9, task 5.1).

Luồng: khách gọi checkout → hệ thống tạo giao dịch `pending` và trả URL cổng → cổng gọi IPN
(server-to-server, có chữ ký) → `process_result` xử lý đúng một lần:

- thất bại: giao dịch `failed`, đơn vẫn giữ ghế tới khi hết hạn (khách thử lại được);
- thành công và đơn còn giữ ghế: giao dịch `succeeded`, đơn `confirmed`, ghế `sold`, sinh vé;
- thành công nhưng đơn đã hết hạn/huỷ hoặc ghế không còn giữ (PRD BR3): giao dịch `refunded`,
  đơn `refunded`, nhả ghế còn giữ. Hoàn tiền thật qua API của cổng ghi nhận là việc vận hành
  (đối soát, task 5.4); hệ thống chỉ đánh dấu.

IPN gửi lặp (cổng retry) không tạo hiệu ứng thứ hai: mọi bước đổi trạng thái là UPDATE có điều
kiện `WHERE status = 'pending'`.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.enums import PaymentProvider, PaymentStatus
from app.common.utils import expect
from app.core.config import settings
from app.core.exceptions import duplicate_resource, invalid_state, resource_not_found
from app.integrations.payments import mock, vnpay
from app.middleware.error_handler import AppError
from app.modules.audit_logs.service import record_audit
from app.modules.bookings import service as bookings_service
from app.modules.payments import repository as payments_repository
from app.modules.payments.repository import PaymentRow
from app.modules.payments.schemas import CheckoutOut, MockIpn, PaymentOut, PaymentResult
from app.modules.showtimes import service as showtimes_service
from app.modules.users.repository import UserRow


logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def provider_unavailable(provider: str) -> AppError:
    return AppError(
        "PAYMENT_PROVIDER_UNAVAILABLE",
        f"Cổng thanh toán {provider} chưa được cấu hình hoặc không dùng được ở môi trường này.",
        status_code=409,
        details={"provider": provider},
    )


def signature_invalid() -> AppError:
    return AppError(
        "PAYMENT_SIGNATURE_INVALID", "Chữ ký kết quả thanh toán không hợp lệ.", status_code=400
    )


def amount_mismatch() -> AppError:
    return AppError(
        "PAYMENT_AMOUNT_MISMATCH", "Số tiền thanh toán không khớp giao dịch.", status_code=400
    )


def mock_enabled() -> bool:
    return settings.ENVIRONMENT != "production"


def vnpay_enabled() -> bool:
    return bool(settings.VNPAY_TMN_CODE and settings.VNPAY_HASH_SECRET)


def _ensure_enabled(provider: str) -> None:
    enabled = mock_enabled() if provider == PaymentProvider.MOCK else vnpay_enabled()
    if not enabled:
        raise provider_unavailable(provider)


def _view(payment: PaymentRow) -> PaymentOut:
    return PaymentOut(
        id=payment.id,
        reservation_id=payment.reservation_id,
        provider=PaymentProvider(payment.provider),
        amount=payment.amount,
        status=PaymentStatus(payment.status),
        txn_ref=payment.idempotency_key,
        provider_txn_id=payment.provider_txn_id,
        paid_at=payment.paid_at,
        created_at=payment.created_at,
    )


# ---- Checkout --------------------------------------------------------------------------


def _payment_url(payment: PaymentRow, *, expires_at: datetime | None, client_ip: str) -> str:
    if payment.provider == PaymentProvider.MOCK:
        return mock.payment_url(settings.PUBLIC_API_URL, payment.id)
    now = _now()
    remaining = (expires_at - now) if expires_at else timedelta(minutes=10)
    return vnpay.payment_url(
        pay_url=settings.VNPAY_PAY_URL,
        tmn_code=settings.VNPAY_TMN_CODE,
        hash_secret=settings.VNPAY_HASH_SECRET,
        txn_ref=payment.idempotency_key,
        amount=payment.amount,
        order_info=f"Thanh toan don ve {payment.reservation_id}",
        return_url=f"{settings.PUBLIC_API_URL}/api/v1/payments/vnpay/return",
        client_ip=client_ip,
        created_at=now,
        expires_in=max(remaining, timedelta(minutes=1)),
    )


def checkout(
    db: Session,
    *,
    user: UserRow,
    reservation_id: int,
    provider: PaymentProvider,
    idempotency_key: str | None,
    client_ip: str | None,
) -> CheckoutOut:
    """Tạo giao dịch cho đơn đang giữ ghế. Gửi lại cùng `Idempotency-Key` trả đúng giao dịch
    cũ thay vì tạo giao dịch mới (khách bấm hai lần, mạng chập chờn)."""
    if idempotency_key:
        existing = payments_repository.get_by_key(db, idempotency_key)
        if existing is not None:
            if existing.reservation_id != reservation_id:
                raise duplicate_resource("idempotency_key", "Idempotency-Key đã dùng cho đơn khác.")
            reservation = bookings_service.get_reservation(
                db, user=user, reservation_id=reservation_id
            )
            url = None
            if existing.status == PaymentStatus.PENDING:
                url = _payment_url(
                    existing, expires_at=reservation.expires_at, client_ip=client_ip or "127.0.0.1"
                )
            return CheckoutOut(payment=_view(existing), payment_url=url, reservation=reservation)

    _ensure_enabled(provider)
    reservation_row = bookings_service.reservation_for_checkout(
        db, user=user, reservation_id=reservation_id
    )
    try:
        payment_id = payments_repository.create(
            db,
            reservation_id=reservation_id,
            provider=provider,
            amount=reservation_row.total,
            idempotency_key=idempotency_key or uuid4().hex,
        )
    except IntegrityError as exc:  # hai request cùng Idempotency-Key đồng thời
        db.rollback()
        raise duplicate_resource("idempotency_key", "Idempotency-Key đang được xử lý.") from exc

    if reservation_row.total == Decimal(0):
        # Voucher trả hết tiền: không cần cổng, xác nhận ngay.
        payment = expect(payments_repository.get(db, payment_id))
        result = _settle(db, payment, success=True, provider_txn_id=f"FREE-{payment_id}", raw=None)
        if result.result != "confirmed":
            raise invalid_state("Đơn không còn giữ ghế, không xác nhận được.")
        return CheckoutOut(
            payment=result.payment,
            payment_url=None,
            reservation=bookings_service.view(db, reservation_id),
        )

    db.commit()
    payment = expect(payments_repository.get(db, payment_id))
    return CheckoutOut(
        payment=_view(payment),
        payment_url=_payment_url(
            payment, expires_at=reservation_row.expires_at, client_ip=client_ip or "127.0.0.1"
        ),
        reservation=bookings_service.view(db, reservation_id),
    )


# ---- Xử lý kết quả ---------------------------------------------------------------------


def _audit(db: Session, payment: PaymentRow, action: str, after: dict[str, Any]) -> None:
    record_audit(
        db,
        actor_id=None,
        action=action,
        entity_type="payments",
        entity_id=payment.id,
        after={"reservation_id": payment.reservation_id, "amount": str(payment.amount), **after},
    )


def _settle(
    db: Session,
    payment: PaymentRow,
    *,
    success: bool,
    provider_txn_id: str | None,
    raw: dict[str, Any] | None,
) -> PaymentResult:
    """Xử lý kết quả đúng một lần (xem docstring module). Tự commit."""
    reservation = bookings_service.get_row(db, payment.reservation_id)
    showtime_id = reservation.showtime_id if reservation else None
    if payment.status != PaymentStatus.PENDING:
        return PaymentResult(result="duplicate", payment=_view(payment))

    def reload() -> PaymentOut:
        return _view(expect(payments_repository.get(db, payment.id)))

    try:
        if not success:
            if not payments_repository.change_status(
                db,
                payment.id,
                from_status=PaymentStatus.PENDING,
                to_status=PaymentStatus.FAILED,
                provider_txn_id=provider_txn_id,
                raw_payload=raw,
            ):
                db.rollback()
                return PaymentResult(result="duplicate", payment=reload())
            _audit(db, payment, "payment.failed", {"provider_txn_id": provider_txn_id})
            db.commit()
            return PaymentResult(result="failed", payment=reload())

        now = _now()
        if not payments_repository.change_status(
            db,
            payment.id,
            from_status=PaymentStatus.PENDING,
            to_status=PaymentStatus.SUCCEEDED,
            provider_txn_id=provider_txn_id,
            paid_at=now,
            raw_payload=raw,
        ):
            db.rollback()
            return PaymentResult(result="duplicate", payment=reload())
        sold = bookings_service.confirm_paid(db, payment.reservation_id)
        if sold is not None:
            _audit(db, payment, "payment.succeeded", {"provider_txn_id": provider_txn_id})
            db.commit()
            if showtime_id is not None:
                showtimes_service.notify_seats(showtime_id, "sold", sold)
            return PaymentResult(result="confirmed", payment=reload())

        # Tiền về nhưng đơn không còn giữ ghế (PRD BR3): làm lại trong transaction mới.
        db.rollback()
        if not payments_repository.change_status(
            db,
            payment.id,
            from_status=PaymentStatus.PENDING,
            to_status=PaymentStatus.REFUNDED,
            provider_txn_id=provider_txn_id,
            paid_at=now,
            raw_payload=raw,
        ):
            db.rollback()
            return PaymentResult(result="duplicate", payment=reload())
        released = bookings_service.mark_refunded(db, payment.reservation_id)
        _audit(db, payment, "payment.refunded", {"reason": "reservation_not_held"})
        db.commit()
        logger.warning("Hoàn tiền tự động cho giao dịch %s: đơn không còn giữ ghế", payment.id)
        if showtime_id is not None:
            showtimes_service.notify_seats(showtime_id, "available", released)
        return PaymentResult(result="refunded", payment=reload())
    except IntegrityError:  # provider_txn_id trùng giao dịch khác
        db.rollback()
        return PaymentResult(result="duplicate", payment=reload())


def handle_mock_ipn(db: Session, body: MockIpn) -> PaymentResult:
    if not mock_enabled():
        raise resource_not_found("Cổng thanh toán")
    if not mock.verify(
        settings.PAYMENT_MOCK_SECRET,
        body.signature,
        body.txn_ref,
        body.transaction_id,
        body.amount,
        body.status,
    ):
        raise signature_invalid()
    payment = payments_repository.get_by_key(db, body.txn_ref)
    if payment is None or payment.provider != PaymentProvider.MOCK:
        raise resource_not_found("Giao dịch")
    if Decimal(body.amount) != payment.amount:
        raise amount_mismatch()
    return _settle(
        db,
        payment,
        success=body.status == "success",
        provider_txn_id=body.transaction_id,
        raw=body.model_dump(),
    )


def simulate_mock(db: Session, *, payment_id: int, result: str) -> PaymentResult:
    """ "Trang cổng" giả: tự ký rồi gọi IPN (chỉ ngoài production)."""
    if not mock_enabled():
        raise resource_not_found("Cổng thanh toán")
    payment = payments_repository.get(db, payment_id)
    if payment is None or payment.provider != PaymentProvider.MOCK:
        raise resource_not_found("Giao dịch")
    txn_id = f"MOCK-{payment.id}-{uuid4().hex[:8]}"
    amount = int(payment.amount)
    signature = mock.sign(
        settings.PAYMENT_MOCK_SECRET, payment.idempotency_key, txn_id, amount, result
    )
    body = MockIpn(
        txn_ref=payment.idempotency_key,
        transaction_id=txn_id,
        amount=amount,
        status="success" if result == "success" else "failed",
        signature=signature,
    )
    return handle_mock_ipn(db, body)


def handle_vnpay_ipn(
    db: Session, params: dict[str, str]
) -> tuple[dict[str, str], PaymentResult | None]:
    """Trả đúng định dạng VNPay chờ (`RspCode`, `Message`), không dùng envelope lỗi chung, kèm
    kết quả xử lý (None nếu IPN bị từ chối) để router gửi email vé."""
    if not vnpay_enabled():
        return {"RspCode": "99", "Message": "Provider not configured"}, None
    if not vnpay.verify(settings.VNPAY_HASH_SECRET, params):
        return {"RspCode": "97", "Message": "Invalid signature"}, None
    payment = payments_repository.get_by_key(db, params.get("vnp_TxnRef", ""))
    if payment is None or payment.provider != PaymentProvider.VNPAY:
        return {"RspCode": "01", "Message": "Order not found"}, None
    if vnpay.amount_of(params) != payment.amount:
        return {"RspCode": "04", "Message": "Invalid amount"}, None
    if payment.status != PaymentStatus.PENDING:
        return {"RspCode": "02", "Message": "Order already confirmed"}, None
    result = _settle(
        db,
        payment,
        success=vnpay.is_success(params),
        provider_txn_id=params.get("vnp_TransactionNo"),
        raw=dict(params),
    )
    return {"RspCode": "00", "Message": "Confirm Success"}, result


def vnpay_return(db: Session, params: dict[str, str]) -> PaymentOut:
    """Trang khách quay về sau khi trả tiền: chỉ đọc trạng thái (IPN mới là nơi cập nhật)."""
    if not vnpay_enabled() or not vnpay.verify(settings.VNPAY_HASH_SECRET, params):
        raise signature_invalid()
    payment = payments_repository.get_by_key(db, params.get("vnp_TxnRef", ""))
    if payment is None:
        raise resource_not_found("Giao dịch")
    return _view(payment)


# ---- Xem -------------------------------------------------------------------------------


def get_payment(db: Session, *, user: UserRow, payment_id: int) -> PaymentOut:
    payment = payments_repository.get(db, payment_id)
    if payment is None:
        raise resource_not_found("Giao dịch")
    # Ai xem được đơn thì xem được giao dịch của đơn (chủ đơn, admin, nhân viên đúng rạp).
    bookings_service.get_reservation(db, user=user, reservation_id=payment.reservation_id)
    return _view(payment)


def list_for_reservation(db: Session, *, user: UserRow, reservation_id: int) -> list[PaymentOut]:
    bookings_service.get_reservation(db, user=user, reservation_id=reservation_id)
    return [_view(p) for p in payments_repository.list_for_reservation(db, reservation_id)]


# ---- Dùng bởi module bookings: ghi khoản hoàn (task 5.3) -------------------------------


def record_refund(
    db: Session,
    *,
    reservation_id: int,
    amount: Decimal,
    reason: str,
    ticket_id: int | None = None,
    actor_id: int | None = None,
) -> None:
    """Ghi một khoản hoàn (không commit). Gọi API hoàn tiền của cổng thuộc đối soát (task 5.4)."""
    if amount <= 0:
        return
    payments_repository.insert_refund(
        db,
        reservation_id=reservation_id,
        ticket_id=ticket_id,
        payment_id=payments_repository.succeeded_payment_id(db, reservation_id),
        amount=amount,
        reason=reason,
        created_by_id=actor_id,
    )


def refunded_total(db: Session, reservation_id: int) -> Decimal:
    return payments_repository.refunded_total(db, reservation_id)


def record_cash(db: Session, *, reservation_id: int, amount: Decimal) -> int:
    """Thu tiền mặt tại quầy (task 6.1): giao dịch `cash` đã thành công. Không commit."""
    return payments_repository.create_settled(
        db,
        reservation_id=reservation_id,
        provider=PaymentProvider.CASH,
        amount=amount,
        idempotency_key=uuid4().hex,
        paid_at=_now(),
    )
