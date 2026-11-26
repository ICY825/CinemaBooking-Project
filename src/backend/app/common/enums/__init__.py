"""Tập giá trị trạng thái dùng chung giữa model, service và schema.

Giá trị phải khớp PRD mục 1.4 và ERD. Cột trong database là VARCHAR (không dùng enum type của
PostgreSQL) để thêm giá trị mới không cần `ALTER TYPE`, và để chạy được cả trên SQLite.
"""

from __future__ import annotations

import enum

from sqlalchemy import Enum


def db_enum(enum_cls: type[enum.Enum]) -> Enum:
    """Lưu enum dạng VARCHAR, kiểm tra giá trị hợp lệ ở phía ứng dụng."""
    return Enum(
        enum_cls,
        native_enum=False,
        length=20,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )


class UserRole(enum.StrEnum):
    CUSTOMER = "customer"
    STAFF = "staff"
    ADMIN = "admin"


class SeatType(enum.StrEnum):
    STANDARD = "standard"
    VIP = "vip"
    COUPLE = "couple"


class AgeRating(enum.StrEnum):
    P = "P"
    K = "K"
    T13 = "T13"
    T16 = "T16"
    T18 = "T18"


class ScreenFormat(enum.StrEnum):
    F2D = "2D"
    F3D = "3D"
    IMAX = "IMAX"


class ShowtimeStatus(enum.StrEnum):
    SCHEDULED = "scheduled"
    CANCELLED = "cancelled"


class DayType(enum.StrEnum):
    WEEKDAY = "weekday"
    WEEKEND = "weekend"
    HOLIDAY = "holiday"


class ShowtimeSeatStatus(enum.StrEnum):
    AVAILABLE = "available"
    HELD = "held"
    SOLD = "sold"
    BLOCKED = "blocked"


class ReservationStatus(enum.StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REFUNDED = "refunded"


class DiscountType(enum.StrEnum):
    PERCENT = "percent"
    AMOUNT = "amount"


class SalesChannel(enum.StrEnum):
    ONLINE = "online"
    COUNTER = "counter"


class TicketStatus(enum.StrEnum):
    VALID = "valid"
    USED = "used"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


class PaymentProvider(enum.StrEnum):
    VNPAY = "vnpay"
    MOMO = "momo"
    CASH = "cash"
    MOCK = "mock"


class PaymentStatus(enum.StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REFUNDED = "refunded"
