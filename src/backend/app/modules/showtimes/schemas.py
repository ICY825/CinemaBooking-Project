from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from app.common.enums import DayType, ScreenFormat, SeatType, ShowtimeStatus
from app.common.schemas.fields import MoneyIn, MoneyOut


# ---- Suất chiếu ------------------------------------------------------------------------


class ShowtimeCreate(BaseModel):
    movie_id: int
    auditorium_id: int
    # Bắt buộc có múi giờ (ví dụ `2026-12-01T19:30:00+07:00`), lưu UTC.
    starts_at: AwareDatetime
    format: ScreenFormat = ScreenFormat.F2D
    base_price: MoneyIn


class ShowtimeUpdate(BaseModel):
    """Chỉ sửa được khi suất chưa bắt đầu và chưa có ghế nào bán/giữ. Giá từng ghế được tính
    lại theo bảng giá hiện hành."""

    auditorium_id: int | None = None
    starts_at: AwareDatetime | None = None
    format: ScreenFormat | None = None
    base_price: MoneyIn | None = None
    row_version: int


class ShowtimeCancel(BaseModel):
    row_version: int
    reason: str | None = Field(None, max_length=255)


class MovieBrief(BaseModel):
    id: int
    title: str
    duration_minutes: int
    age_rating: str
    poster_url: str | None


class PlaceBrief(BaseModel):
    cinema_id: int
    cinema_name: str
    auditorium_id: int
    auditorium_name: str


class ShowtimeOut(BaseModel):
    id: int
    movie: MovieBrief
    place: PlaceBrief
    starts_at: datetime
    ends_at: datetime
    format: ScreenFormat
    base_price: MoneyOut
    status: ShowtimeStatus
    total_seats: int
    available_seats: int
    price_from: MoneyOut | None  # giá thấp nhất trong các ghế còn trống
    row_version: int


class ShowtimeSeatOut(BaseModel):
    seat_id: int
    col_number: int
    seat_type: SeatType
    status: str  # available | held | sold | blocked; ghế giữ quá hạn hiển thị available
    price: MoneyOut


class ShowtimeSeatRowOut(BaseModel):
    row_label: str
    seats: list[ShowtimeSeatOut]


class ShowtimeSeatMapOut(BaseModel):
    showtime: ShowtimeOut
    rows: list[ShowtimeSeatRowOut]


# ---- Bảng giá --------------------------------------------------------------------------

Surcharge = Annotated[Decimal, Field(ge=-1_000_000, le=1_000_000, max_digits=12, decimal_places=2)]
RuleName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class PriceRuleOut(BaseModel):
    id: int
    name: str
    seat_type: SeatType | None
    day_type: DayType | None
    format: ScreenFormat | None
    time_from: time | None
    time_to: time | None
    surcharge: MoneyOut
    priority: int
    is_active: bool


class PriceRuleCreate(BaseModel):
    """Tiêu chí để trống = khớp mọi giá trị. Xem `app/modules/showtimes/pricing.py`."""

    name: RuleName
    seat_type: SeatType | None = None
    day_type: DayType | None = None
    format: ScreenFormat | None = None
    time_from: time | None = None
    time_to: time | None = None
    surcharge: Surcharge
    priority: int = Field(0, ge=0, le=1000)
    is_active: bool = True

    @model_validator(mode="after")
    def _window(self) -> Self:
        if self.time_from is not None and self.time_from == self.time_to:
            raise ValueError("Khung giờ rỗng: time_from bằng time_to")
        return self


class PriceRuleUpdate(BaseModel):
    """PATCH từng phần; gửi `null` để bỏ một tiêu chí (khớp mọi giá trị)."""

    name: RuleName | None = None
    seat_type: SeatType | None = None
    day_type: DayType | None = None
    format: ScreenFormat | None = None
    time_from: time | None = None
    time_to: time | None = None
    surcharge: Surcharge | None = None
    priority: int | None = Field(None, ge=0, le=1000)
    is_active: bool | None = None


class AppliedRule(BaseModel):
    id: int
    name: str
    surcharge: MoneyOut


class PriceQuoteOut(BaseModel):
    seat_type: SeatType
    day_type: DayType
    base_price: MoneyOut
    seat_rule: AppliedRule | None
    time_rule: AppliedRule | None
    price: MoneyOut


# ---- Ngày lễ ---------------------------------------------------------------------------


class HolidayIn(BaseModel):
    day: date
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class HolidayOut(BaseModel):
    day: date
    name: str
