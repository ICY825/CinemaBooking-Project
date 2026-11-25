from __future__ import annotations

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.common.enums import AgeRating


class MovieStatus(enum.StrEnum):
    """Suy ra từ ngày khởi chiếu/ngày kết thúc so với hôm nay (giờ Việt Nam), không lưu DB."""

    NOW_SHOWING = "now_showing"
    COMING_SOON = "coming_soon"
    ENDED = "ended"


MovieSort = Literal[
    "title",
    "-title",
    "release_date",
    "-release_date",
    "rating",
    "-rating",
    "created_at",
    "-created_at",
]

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
GenreName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Url = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=500, pattern=r"^https?://\S+$")
]
Rating = Annotated[Decimal, Field(ge=0, le=10, max_digits=3, decimal_places=1)]
GenreIds = Annotated[list[int], Field(max_length=10)]


# ---- Thể loại --------------------------------------------------------------------------


class GenreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class GenreIn(BaseModel):
    name: GenreName


# ---- Phim ------------------------------------------------------------------------------


def _check_dates(release_date: date | None, end_date: date | None) -> None:
    if release_date and end_date and end_date < release_date:
        raise ValueError("Ngày kết thúc chiếu phải sau hoặc bằng ngày khởi chiếu")


class MovieCreate(BaseModel):
    title: Title
    description: str | None = Field(None, max_length=5000)
    duration_minutes: int = Field(ge=1, le=600)
    age_rating: AgeRating = AgeRating.P
    rating: Rating | None = None
    language: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    director: ShortText | None = None
    release_date: date | None = None
    end_date: date | None = None
    poster_url: Url | None = None
    trailer_url: Url | None = None
    genre_ids: GenreIds = Field(default_factory=list)

    @model_validator(mode="after")
    def _dates(self) -> Self:
        _check_dates(self.release_date, self.end_date)
        return self


class MovieUpdate(BaseModel):
    """PATCH từng phần (SPEC 3.1). `genre_ids` có mặt thì thay toàn bộ danh sách thể loại."""

    title: Title | None = None
    description: str | None = Field(None, max_length=5000)
    duration_minutes: int | None = Field(None, ge=1, le=600)
    age_rating: AgeRating | None = None
    rating: Rating | None = None
    language: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    director: ShortText | None = None
    release_date: date | None = None
    end_date: date | None = None
    poster_url: Url | None = None
    trailer_url: Url | None = None
    genre_ids: GenreIds | None = None
    row_version: int


class MovieOut(BaseModel):
    id: int
    title: str
    description: str | None
    duration_minutes: int
    age_rating: AgeRating
    rating: float | None  # trả số trong JSON, không trả chuỗi như Decimal
    language: str | None
    director: str | None
    release_date: date | None
    end_date: date | None
    poster_url: str | None
    trailer_url: str | None
    status: MovieStatus
    genres: list[GenreOut]
    row_version: int
    created_at: datetime
    updated_at: datetime
