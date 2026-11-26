from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.common.enums import PaymentProvider, PaymentStatus
from app.common.schemas.fields import MoneyOut
from app.modules.bookings.schemas import ReservationOut


class CheckoutRequest(BaseModel):
    provider: Literal[PaymentProvider.MOCK, PaymentProvider.VNPAY] = PaymentProvider.MOCK


class PaymentOut(BaseModel):
    id: int
    reservation_id: int
    provider: PaymentProvider
    amount: MoneyOut
    status: PaymentStatus
    txn_ref: str  # mã giao dịch phía hệ thống, gửi sang cổng (vnp_TxnRef)
    provider_txn_id: str | None
    paid_at: datetime | None
    created_at: datetime


class CheckoutOut(BaseModel):
    payment: PaymentOut
    # URL chuyển khách sang cổng; None khi đơn 0đ (xác nhận ngay, không cần cổng).
    payment_url: str | None
    reservation: ReservationOut


class MockIpn(BaseModel):
    """Kết quả cổng giả gửi về. `signature` = HMAC-SHA256 (xem integrations/payments/mock.py)."""

    txn_ref: str = Field(max_length=64)
    transaction_id: str = Field(min_length=1, max_length=100)
    amount: int = Field(ge=0)
    status: Literal["success", "failed"]
    signature: str = Field(max_length=128)


class PaymentResult(BaseModel):
    """Kết quả xử lý IPN: `confirmed` (đơn xác nhận, có vé), `failed` (thanh toán lỗi, đơn vẫn
    giữ ghế tới khi hết hạn), `refunded` (tiền về nhưng đơn đã hết hạn/huỷ: hoàn tự động),
    `duplicate` (IPN gửi lặp, không làm gì thêm)."""

    result: Literal["confirmed", "failed", "refunded", "duplicate"]
    payment: PaymentOut
