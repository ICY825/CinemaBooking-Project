"""Bộ tính giá vé (PRD F4.3, SPEC mục 7)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal

from app.common.enums import DayType
from app.modules.showtimes.pricing import (
    PriceContext,
    PricingRule,
    context_for,
    day_type_of,
    quote,
    round_to_thousand,
)


def rule(rule_id, surcharge, *, priority=0, **criteria):
    fields = {
        "seat_type": None,
        "day_type": None,
        "format": None,
        "time_from": None,
        "time_to": None,
    }
    return PricingRule(
        id=rule_id,
        name=f"R{rule_id}",
        surcharge=Decimal(surcharge),
        priority=priority,
        **{**fields, **criteria},
    )


def ctx(*, day_type=DayType.WEEKDAY, at=time(14, 0), fmt="2D", base="75000"):
    return PriceContext(base_price=Decimal(base), format=fmt, day_type=day_type, local_time=at)


def test_round_to_thousand_half_up():
    assert round_to_thousand(Decimal("75499.99")) == Decimal(75000)
    assert round_to_thousand(Decimal("75500")) == Decimal(76000)
    assert round_to_thousand(Decimal("0")) == Decimal(0)


def test_day_type_and_local_time_use_vietnam_time():
    saturday = date(2026, 11, 28)
    assert day_type_of(saturday, []) == DayType.WEEKEND
    assert day_type_of(date(2026, 11, 27), []) == DayType.WEEKDAY
    assert day_type_of(date(2026, 11, 27), [date(2026, 11, 27)]) == DayType.HOLIDAY

    # 18:00 UTC thứ Sáu = 01:00 sáng thứ Bảy giờ Việt Nam.
    c = context_for(
        starts_at=datetime(2026, 11, 27, 18, 0, tzinfo=UTC),
        format="2D",
        base_price=Decimal(1),
        holidays=[],
    )
    assert (c.day_type, c.local_time) == (DayType.WEEKEND, time(1, 0))


def test_seat_and_time_surcharges_add_up():
    rules = [rule(1, "20000", seat_type="vip"), rule(2, "10000", day_type="weekend")]
    weekend = ctx(day_type=DayType.WEEKEND)
    assert quote(rules, weekend, "vip").price == Decimal(105000)
    assert quote(rules, weekend, "standard").price == Decimal(85000)
    assert quote(rules, ctx(), "standard").price == Decimal(75000)


def test_only_highest_priority_rule_per_group_applies():
    rules = [
        rule(1, "10000", day_type="weekend", priority=1),
        rule(2, "25000", day_type="weekend", time_from=time(18), time_to=time(23), priority=5),
        rule(3, "15000", day_type="weekend", priority=5),  # cùng priority, id lớn hơn: thua
    ]
    evening = quote(rules, ctx(day_type=DayType.WEEKEND, at=time(19, 30)), "standard")
    assert (evening.price, evening.time_rule.id) == (Decimal(100000), 2)
    afternoon = quote(rules, ctx(day_type=DayType.WEEKEND, at=time(14)), "standard")
    assert afternoon.time_rule.id == 3


def test_time_window_is_half_open_and_can_wrap_midnight():
    late = [rule(1, "-10000", time_from=time(22), time_to=time(2))]
    assert quote(late, ctx(at=time(23, 30)), "standard").price == Decimal(65000)
    assert quote(late, ctx(at=time(1, 59)), "standard").price == Decimal(65000)
    assert quote(late, ctx(at=time(2, 0)), "standard").price == Decimal(75000)
    morning = [rule(1, "-20000", time_to=time(12))]
    assert quote(morning, ctx(at=time(11, 59)), "standard").price == Decimal(55000)
    assert quote(morning, ctx(at=time(12)), "standard").price == Decimal(75000)


def test_format_criteria_and_price_never_negative():
    rules = [rule(1, "30000", format="IMAX"), rule(2, "-999999", seat_type="standard")]
    assert quote(rules, ctx(fmt="IMAX"), "vip").price == Decimal(105000)
    assert quote(rules, ctx(), "standard").price == Decimal(0)
