"""Điểm tập hợp model cho Alembic.

Module này chỉ import để đăng ký toàn bộ bảng vào `Base.metadata`; không chứa logic. Code
nghiệp vụ import model từ module sở hữu, không import từ đây.

Thêm bảng mới: tạo model trong module sở hữu rồi thêm import vào danh sách dưới, nếu không
`alembic revision --autogenerate` sẽ bỏ sót hoặc coi bảng là dư.
"""

from __future__ import annotations

from app.core.database import Base
from app.modules.audit_logs.models import AuditLog
from app.modules.bookings.models import Reservation, ReservationCombo, Ticket
from app.modules.cinemas.models import Auditorium, Cinema, Seat
from app.modules.concessions.models import Combo
from app.modules.invoices.models import Invoice
from app.modules.movies.models import Genre, Movie, movie_genres
from app.modules.payments.models import Payment, Refund
from app.modules.promotions.models import Voucher
from app.modules.showtimes.models import Holiday, PriceRule, Showtime, ShowtimeSeat
from app.modules.users.models import User


__all__ = [
    "AuditLog",
    "Auditorium",
    "Base",
    "Cinema",
    "Combo",
    "Genre",
    "Holiday",
    "Invoice",
    "Movie",
    "Payment",
    "PriceRule",
    "Refund",
    "Reservation",
    "ReservationCombo",
    "Seat",
    "Showtime",
    "ShowtimeSeat",
    "Ticket",
    "User",
    "Voucher",
    "movie_genres",
]
