from __future__ import annotations

from datetime import datetime
from typing import Self

from pydantic import BaseModel, Field, model_validator

from app.common.enums import ReservationStatus, SalesChannel, SeatType
from app.common.schemas.fields import MoneyOut
from app.core.config import settings
from app.modules.promotions.schemas import VoucherCode


class ComboItem(BaseModel):
    combo_id: int
    quantity: int = Field(ge=1, le=10)


class ReservationCreate(BaseModel):
    """Giữ ghế: tối đa `MAX_SEATS_PER_RESERVATION` (8) ghế, giữ `SEAT_HOLD_MINUTES` (10) phút."""

    showtime_id: int
    seat_ids: list[int] = Field(min_length=1, max_length=settings.MAX_SEATS_PER_RESERVATION)
    combos: list[ComboItem] = Field(default_factory=list, max_length=10)
    voucher_code: VoucherCode | None = None

    @model_validator(mode="after")
    def _unique(self) -> Self:
        if len(set(self.seat_ids)) != len(self.seat_ids):
            raise ValueError("Ghế bị chọn trùng")
        if len({c.combo_id for c in self.combos}) != len(self.combos):
            raise ValueError("Combo bị lặp, hãy gộp số lượng")
        return self


class ShowtimeBrief(BaseModel):
    id: int
    movie_title: str
    starts_at: datetime
    format: str
    cinema_id: int
    cinema_name: str
    auditorium_name: str


class ReservedSeatOut(BaseModel):
    seat_id: int
    row_label: str
    col_number: int
    seat_type: SeatType
    price: MoneyOut


class ComboLineOut(BaseModel):
    combo_id: int
    name: str
    quantity: int
    unit_price: MoneyOut
    line_total: MoneyOut


class TicketOut(BaseModel):
    """Vé của đơn đã thanh toán. `code` là mã in trong QR (task 5.2 thêm chữ ký và PDF)."""

    id: int
    code: str
    qr: str  # nội dung mã QR có chữ ký (CB1.<code>.<chữ ký>), soát vé bằng POST /checkin
    seat_id: int
    row_label: str
    col_number: int
    price: MoneyOut
    status: str  # valid | used | cancelled | refunded
    exchanged_from_id: int | None


class ReservationOut(BaseModel):
    """`seats`: ghế đang giữ (pending) hoặc đã mua (confirmed); đơn đã huỷ/hết hạn/hoàn tiền
    đã nhả ghế nên danh sách rỗng, số tiền vẫn giữ để đối chiếu."""

    id: int
    code: str
    status: ReservationStatus
    channel: SalesChannel
    showtime: ShowtimeBrief
    seats: list[ReservedSeatOut]
    combos: list[ComboLineOut]
    voucher_code: str | None
    subtotal: MoneyOut
    discount: MoneyOut
    total: MoneyOut
    expires_at: datetime | None
    seconds_left: int | None  # thời gian giữ ghế còn lại (pending)
    tickets: list[TicketOut]  # có khi đơn đã thanh toán (confirmed)
    created_at: datetime
    row_version: int


class CheckinRequest(BaseModel):
    qr: str = Field(min_length=10, max_length=200)


class CheckinOut(BaseModel):
    ticket_id: int
    status: str
    checked_in_at: datetime
    seat_label: str
    seat_type: SeatType
    movie_title: str
    cinema_name: str
    auditorium_name: str
    starts_at: datetime


class InvoiceLineOut(BaseModel):
    description: str
    quantity: int
    unit_price: MoneyOut
    amount: MoneyOut


class InvoiceOut(BaseModel):
    number: str
    reservation_id: int
    issued_at: datetime
    lines: list[InvoiceLineOut]
    subtotal: MoneyOut
    discount: MoneyOut
    vat_rate_percent: int
    vat: MoneyOut  # đã gồm trong tổng
    total: MoneyOut


class TicketRefundOut(BaseModel):
    """Mức hoàn của một vé theo chính sách (SPEC mục 8); sau khi huỷ thì là kết quả thực tế."""

    ticket_id: int
    ticket_status: str
    hours_before_showtime: float
    paid_amount: MoneyOut
    refund_percent: int
    refund_amount: MoneyOut
    refundable: bool
    exchangeable: bool
    reservation_status: str


class ExchangeRequest(BaseModel):
    showtime_id: int
    seat_id: int


class PosSaleRequest(BaseModel):
    """Bán tại quầy (PRD F7): thu tiền mặt, xác nhận ngay. `customer_email` để tích điểm."""

    showtime_id: int
    seat_ids: list[int] = Field(min_length=1, max_length=settings.MAX_SEATS_PER_RESERVATION)
    combos: list[ComboItem] = Field(default_factory=list, max_length=10)
    voucher_code: VoucherCode | None = None
    customer_email: str | None = Field(None, max_length=255)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        if len(set(self.seat_ids)) != len(self.seat_ids):
            raise ValueError("Ghế bị chọn trùng")
        return self
