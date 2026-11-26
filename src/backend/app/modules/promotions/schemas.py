from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from app.common.enums import DiscountType
from app.common.schemas.fields import MoneyIn, MoneyOut


VoucherCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z0-9_-]{3,30}$"),
]


class VoucherOut(BaseModel):
    id: int
    code: str
    description: str | None
    discount_type: DiscountType
    discount_value: MoneyOut
    max_discount: MoneyOut | None
    min_subtotal: MoneyOut
    valid_from: datetime | None
    valid_to: datetime | None
    usage_limit: int | None
    used_count: int
    is_active: bool
    row_version: int


def _check(
    discount_type: DiscountType | None,
    value: Decimal | None,
    valid_from: datetime | None,
    valid_to: datetime | None,
) -> None:
    if discount_type == DiscountType.PERCENT and value is not None and not 0 < value <= 100:
        raise ValueError("Giảm theo phần trăm phải trong khoảng (0, 100]")
    if discount_type == DiscountType.AMOUNT and value is not None and value <= 0:
        raise ValueError("Số tiền giảm phải lớn hơn 0")
    if valid_from and valid_to and valid_to <= valid_from:
        raise ValueError("valid_to phải sau valid_from")


class VoucherCreate(BaseModel):
    code: VoucherCode
    description: str | None = Field(None, max_length=255)
    discount_type: DiscountType
    discount_value: MoneyIn
    max_discount: MoneyIn | None = None
    min_subtotal: MoneyIn = Decimal(0)
    valid_from: AwareDatetime | None = None
    valid_to: AwareDatetime | None = None
    usage_limit: int | None = Field(None, ge=1)
    is_active: bool = True

    @model_validator(mode="after")
    def _rules(self) -> Self:
        _check(self.discount_type, self.discount_value, self.valid_from, self.valid_to)
        return self


class VoucherUpdate(BaseModel):
    """Không đổi được `code` và `discount_type`. `null` xoá các giới hạn tuỳ chọn."""

    description: str | None = Field(None, max_length=255)
    discount_value: MoneyIn | None = None
    max_discount: MoneyIn | None = None
    min_subtotal: MoneyIn | None = None
    valid_from: AwareDatetime | None = None
    valid_to: AwareDatetime | None = None
    usage_limit: int | None = Field(None, ge=1)
    is_active: bool | None = None
    row_version: int


class VoucherCheck(BaseModel):
    code: VoucherCode
    subtotal: MoneyIn


class VoucherCheckOut(BaseModel):
    code: str
    subtotal: MoneyOut
    discount: MoneyOut
    total: MoneyOut
