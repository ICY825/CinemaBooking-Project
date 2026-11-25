from __future__ import annotations

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.common.enums import SeatType
from app.common.schemas.fields import Phone


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
City = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=255)]
RoomName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
# Hàng ghế A..Z, sau đó AA..ZZ cho phòng rất lớn.
RowLabel = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z]{1,2}$")]
CleaningMinutes = Annotated[int, Field(ge=0, le=120)]

MAX_SEATS_PER_AUDITORIUM = 600
MAX_COLUMNS = 40


# ---- Rạp -------------------------------------------------------------------------------


class CinemaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    city: str
    address: str
    phone: str | None
    row_version: int


class CinemaCreate(BaseModel):
    name: Name
    city: City
    address: Address
    phone: Phone | None = None


class CinemaUpdate(BaseModel):
    name: Name | None = None
    city: City | None = None
    address: Address | None = None
    phone: Phone | None = None
    row_version: int


# ---- Phòng chiếu -----------------------------------------------------------------------


class AuditoriumOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cinema_id: int
    name: str
    cleaning_minutes: int
    seat_count: int  # số ghế đang dùng (is_active)
    row_version: int


class CinemaDetail(CinemaOut):
    auditoriums: list[AuditoriumOut]


class AuditoriumCreate(BaseModel):
    name: RoomName
    cleaning_minutes: CleaningMinutes = 15


class AuditoriumUpdate(BaseModel):
    name: RoomName | None = None
    cleaning_minutes: CleaningMinutes | None = None
    row_version: int


# ---- Sơ đồ ghế -------------------------------------------------------------------------


class SeatIn(BaseModel):
    row_label: RowLabel
    col_number: int = Field(ge=1, le=MAX_COLUMNS)
    seat_type: SeatType = SeatType.STANDARD


class SeatLayout(BaseModel):
    """Sinh sơ đồ hình chữ nhật: mỗi hàng `cols` ghế; hàng ghế đôi có `cols // 2` ghế.

    Ví dụ phòng 8 hàng x 12 ghế, VIP hàng D-F, hàng H ghế đôi:
    `{"rows": ["A","B","C","D","E","F","G","H"], "cols": 12, "vip_rows": ["D","E","F"],
    "couple_rows": ["H"]}`
    """

    rows: list[RowLabel] = Field(min_length=1, max_length=30)
    cols: int = Field(ge=1, le=MAX_COLUMNS)
    vip_rows: list[RowLabel] = Field(default_factory=list)
    couple_rows: list[RowLabel] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_rows(self) -> Self:
        if len(set(self.rows)) != len(self.rows):
            raise ValueError("Tên hàng bị lặp")
        unknown = (set(self.vip_rows) | set(self.couple_rows)) - set(self.rows)
        if unknown:
            raise ValueError(f"Hàng không có trong rows: {sorted(unknown)}")
        if set(self.vip_rows) & set(self.couple_rows):
            raise ValueError("Một hàng không thể vừa là VIP vừa là ghế đôi")
        return self

    def to_seats(self) -> list[SeatIn]:
        seats = []
        for row in self.rows:
            if row in self.couple_rows:
                seat_type, count = SeatType.COUPLE, max(1, self.cols // 2)
            elif row in self.vip_rows:
                seat_type, count = SeatType.VIP, self.cols
            else:
                seat_type, count = SeatType.STANDARD, self.cols
            seats += [
                SeatIn(row_label=row, col_number=c, seat_type=seat_type)
                for c in range(1, count + 1)
            ]
        return seats


class SeatMapUpdate(BaseModel):
    """Lưu template sơ đồ ghế của phòng: gửi đúng một trong `seats` (danh sách tường minh,
    dùng cho phòng không vuông vức) hoặc `layout` (sinh tự động). `row_version` là phiên bản
    của phòng chiếu."""

    row_version: int
    seats: list[SeatIn] | None = Field(None, min_length=1, max_length=MAX_SEATS_PER_AUDITORIUM)
    layout: SeatLayout | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.seats is None) == (self.layout is None):
            raise ValueError("Gửi đúng một trong hai trường: seats hoặc layout")
        seats = self.resolved_seats()
        if len(seats) > MAX_SEATS_PER_AUDITORIUM:
            raise ValueError(f"Phòng tối đa {MAX_SEATS_PER_AUDITORIUM} ghế")
        positions = [(s.row_label, s.col_number) for s in seats]
        if len(set(positions)) != len(positions):
            raise ValueError("Có ghế bị khai báo trùng vị trí (hàng, cột)")
        return self

    def resolved_seats(self) -> list[SeatIn]:
        if self.layout is not None:
            return self.layout.to_seats()
        return list(self.seats or [])


class SeatOut(BaseModel):
    id: int
    col_number: int
    seat_type: SeatType


class SeatRowOut(BaseModel):
    row_label: str
    seats: list[SeatOut]


class SeatMapOut(BaseModel):
    auditorium: AuditoriumOut
    total_seats: int
    seat_counts: dict[SeatType, int]
    rows: list[SeatRowOut]
