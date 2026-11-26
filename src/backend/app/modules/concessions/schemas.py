from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.common.schemas.fields import MoneyIn, MoneyOut


ComboName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class ComboOut(BaseModel):
    id: int
    name: str
    description: str | None
    price: MoneyOut
    is_active: bool
    row_version: int


class ComboCreate(BaseModel):
    name: ComboName
    description: str | None = Field(None, max_length=500)
    price: MoneyIn
    is_active: bool = True


class ComboUpdate(BaseModel):
    """Đổi giá không ảnh hưởng đơn đã đặt (giá chốt trong `reservation_combos.unit_price`).
    Ngừng bán thì đặt `is_active = false` (không xoá: đơn cũ còn tham chiếu)."""

    name: ComboName | None = None
    description: str | None = Field(None, max_length=500)
    price: MoneyIn | None = None
    is_active: bool | None = None
    row_version: int
