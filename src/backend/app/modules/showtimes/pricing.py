"""Tính giá vé từng ghế (PRD F4.3, SPEC mục 7). Thuần logic, không truy cập DB.

    giá = làm_tròn_1000( base_price + phụ thu ghế + phụ thu thời gian )

- **Phụ thu ghế:** các quy tắc có `seat_type`. Trong các quy tắc khớp, chỉ lấy quy tắc có
  `priority` cao nhất (bằng nhau thì quy tắc tạo trước, id nhỏ hơn).
- **Phụ thu thời gian:** các quy tắc không có `seat_type` (cuối tuần, ngày lễ, khung giờ,
  định dạng...). Cũng chỉ lấy một quy tắc khớp có `priority` cao nhất. Muốn cộng dồn, ví dụ
  "tối cuối tuần", thì tạo một quy tắc riêng gộp cả hai điều kiện với `priority` cao hơn.
- Tiêu chí để trống (`None`) nghĩa là khớp mọi giá trị. Khung giờ `[time_from, time_to)` theo
  giờ Việt Nam; `time_from > time_to` là khung qua nửa đêm (ví dụ 22:00 → 02:00).
- Phụ thu có thể âm (giảm giá suất sáng); giá cuối không âm. Làm tròn nửa lên đến 1.000đ.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal

from app.common.enums import DayType
from app.core.constants import LOCAL_TZ


_THOUSAND = Decimal(1000)


@dataclass(frozen=True)
class PricingRule:
    id: int
    name: str
    seat_type: str | None
    day_type: str | None
    format: str | None
    time_from: time | None
    time_to: time | None
    surcharge: Decimal
    priority: int


@dataclass(frozen=True)
class PriceContext:
    """Thông tin của suất chiếu dùng chung cho mọi ghế."""

    base_price: Decimal
    format: str
    day_type: DayType
    local_time: time


@dataclass(frozen=True)
class PriceQuote:
    price: Decimal
    seat_rule: PricingRule | None
    time_rule: PricingRule | None


def round_to_thousand(amount: Decimal) -> Decimal:
    return (amount / _THOUSAND).quantize(Decimal(1), rounding=ROUND_HALF_UP) * _THOUSAND


def day_type_of(local_day: date, holidays: Iterable[date]) -> DayType:
    if local_day in set(holidays):
        return DayType.HOLIDAY
    return DayType.WEEKEND if local_day.weekday() >= 5 else DayType.WEEKDAY


def context_for(
    *, starts_at: datetime, format: str, base_price: Decimal, holidays: Iterable[date]
) -> PriceContext:
    local = starts_at.astimezone(LOCAL_TZ)
    return PriceContext(
        base_price=base_price,
        format=format,
        day_type=day_type_of(local.date(), holidays),
        local_time=local.time().replace(tzinfo=None),
    )


def _in_window(value: time, start: time | None, end: time | None) -> bool:
    if start is None and end is None:
        return True
    if start is None:
        return value < end  # type: ignore[operator]
    if end is None:
        return value >= start
    if start <= end:
        return start <= value < end
    return value >= start or value < end  # khung qua nửa đêm


def matches(rule: PricingRule, ctx: PriceContext, seat_type: str | None) -> bool:
    return (
        (rule.seat_type is None or rule.seat_type == seat_type)
        and (rule.day_type is None or rule.day_type == ctx.day_type)
        and (rule.format is None or rule.format == ctx.format)
        and _in_window(ctx.local_time, rule.time_from, rule.time_to)
    )


def _best(rules: Iterable[PricingRule]) -> PricingRule | None:
    return max(rules, key=lambda r: (r.priority, -r.id), default=None)


def quote(rules: Sequence[PricingRule], ctx: PriceContext, seat_type: str) -> PriceQuote:
    seat_rule = _best(r for r in rules if r.seat_type is not None and matches(r, ctx, seat_type))
    time_rule = _best(r for r in rules if r.seat_type is None and matches(r, ctx, seat_type))
    amount = ctx.base_price
    for rule in (seat_rule, time_rule):
        if rule is not None:
            amount += rule.surcharge
    return PriceQuote(
        price=max(Decimal(0), round_to_thousand(amount)), seat_rule=seat_rule, time_rule=time_rule
    )
