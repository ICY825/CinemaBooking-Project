"""Use case suất chiếu, tồn kho ghế theo suất, bảng giá và ngày lễ (PRD F4, task 3.1–3.3).

Service sở hữu transaction: gọi repository, ghi audit trong cùng transaction rồi mới commit.
Dữ liệu phim và phòng chiếu lấy qua service của module sở hữu (ARCHITECTURE mục 5.3).

Tạo suất = một transaction: khoá dòng phòng chiếu, kiểm trùng lịch, ghi suất, sinh một dòng
`showtime_seats` cho mỗi ghế đang dùng với giá chốt theo bảng giá lúc đó (PRD F4.4).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.common.enums import ScreenFormat, SeatType, ShowtimeSeatStatus, ShowtimeStatus
from app.common.schemas.pagination import Page
from app.common.utils import expect
from app.common.utils.pagination import PageParams
from app.core.constants import LOCAL_TZ
from app.core.exceptions import (
    duplicate_resource,
    invalid_state,
    resource_not_found,
    validation_error,
    version_conflict,
)
from app.modules.audit_logs.service import record_audit, snapshot
from app.modules.cinemas import service as cinemas_service
from app.modules.cinemas.repository import AuditoriumInfo, SeatRow
from app.modules.movies import service as movies_service
from app.modules.movies.repository import MovieRow
from app.modules.showtimes import pricing, realtime
from app.modules.showtimes import repository as showtimes_repository
from app.modules.showtimes.exceptions import seat_taken, showtime_conflict
from app.modules.showtimes.repository import HolidayRow, PriceRuleRow, ShowtimeRow
from app.modules.showtimes.schemas import (
    AppliedRule,
    HolidayIn,
    HolidayOut,
    MovieBrief,
    PlaceBrief,
    PriceQuoteOut,
    PriceRuleCreate,
    PriceRuleOut,
    PriceRuleUpdate,
    ShowtimeCancel,
    ShowtimeCreate,
    ShowtimeOut,
    ShowtimeSeatMapOut,
    ShowtimeSeatOut,
    ShowtimeSeatRowOut,
    ShowtimeUpdate,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _field_error(field: str, message: str) -> Exception:
    return validation_error(
        message, [{"location": ["body", field], "message": message, "type": "value_error"}]
    )


# ---- Dùng bởi module khác --------------------------------------------------------------


def upcoming_count_for_movie(db: Session, movie_id: int) -> int:
    """Số suất `scheduled` chưa kết thúc của phim."""
    return showtimes_repository.count_upcoming_for_movie(db, movie_id, _now())


def upcoming_count_for_auditoriums(db: Session, auditorium_ids: Sequence[int]) -> int:
    """Số suất `scheduled` chưa kết thúc tại các phòng."""
    return showtimes_repository.count_upcoming_for_auditoriums(db, auditorium_ids, _now())


# ---- Định giá --------------------------------------------------------------------------


def _pricing_rules(db: Session) -> list[pricing.PricingRule]:
    return [
        pricing.PricingRule(
            id=r.id,
            name=r.name,
            seat_type=r.seat_type,
            day_type=r.day_type,
            format=r.format,
            time_from=r.time_from,
            time_to=r.time_to,
            surcharge=r.surcharge,
            priority=r.priority,
        )
        for r in showtimes_repository.list_price_rules(db, active_only=True)
    ]


def _price_context(
    db: Session, *, starts_at: datetime, format: str, base_price: Decimal
) -> pricing.PriceContext:
    local_day = starts_at.astimezone(LOCAL_TZ).date()
    return pricing.context_for(
        starts_at=starts_at,
        format=format,
        base_price=base_price,
        holidays=showtimes_repository.holidays_between(db, local_day, local_day),
    )


def _priced_seats(
    db: Session, *, starts_at: datetime, format: str, base_price: Decimal, seats: list[SeatRow]
) -> list[dict[str, Any]]:
    ctx = _price_context(db, starts_at=starts_at, format=format, base_price=base_price)
    rules = _pricing_rules(db)
    return [
        {"seat_id": seat.id, "price": pricing.quote(rules, ctx, seat.seat_type).price}
        for seat in seats
    ]


def quote_price(
    db: Session,
    *,
    base_price: Decimal,
    format: ScreenFormat,
    starts_at: datetime,
    seat_type: SeatType,
) -> PriceQuoteOut:
    """Xem trước giá một ghế theo bảng giá hiện hành (không ghi gì)."""
    ctx = _price_context(db, starts_at=starts_at, format=format.value, base_price=base_price)
    result = pricing.quote(_pricing_rules(db), ctx, seat_type.value)

    def applied(rule: pricing.PricingRule | None) -> AppliedRule | None:
        return AppliedRule(id=rule.id, name=rule.name, surcharge=rule.surcharge) if rule else None

    return PriceQuoteOut(
        seat_type=seat_type,
        day_type=ctx.day_type,
        base_price=base_price,
        seat_rule=applied(result.seat_rule),
        time_rule=applied(result.time_rule),
        price=result.price,
    )


# ---- Trình bày -------------------------------------------------------------------------


def _views(db: Session, rows: list[ShowtimeRow]) -> list[ShowtimeOut]:
    movies = movies_service.movies_by_id(db, [r.movie_id for r in rows])
    places = cinemas_service.auditorium_infos(db, [r.auditorium_id for r in rows])
    stats = showtimes_repository.seat_stats(db, [r.id for r in rows], _now())
    views = []
    for row in rows:
        movie, place, stat = movies[row.movie_id], places[row.auditorium_id], stats.get(row.id)
        views.append(
            ShowtimeOut(
                id=row.id,
                movie=MovieBrief(
                    id=movie.id,
                    title=movie.title,
                    duration_minutes=movie.duration_minutes,
                    age_rating=movie.age_rating,
                    poster_url=movie.poster_url,
                ),
                place=PlaceBrief(
                    cinema_id=place.cinema_id,
                    cinema_name=place.cinema_name,
                    auditorium_id=place.id,
                    auditorium_name=place.name,
                ),
                starts_at=row.starts_at,
                ends_at=row.ends_at,
                format=ScreenFormat(row.format),
                base_price=row.base_price,
                status=ShowtimeStatus(row.status),
                total_seats=stat.total if stat else 0,
                available_seats=stat.available if stat else 0,
                price_from=stat.price_from if stat else None,
                row_version=row.row_version,
            )
        )
    return views


def _view(db: Session, row: ShowtimeRow) -> ShowtimeOut:
    return _views(db, [row])[0]


def _get_or_404(db: Session, showtime_id: int) -> ShowtimeRow:
    row = showtimes_repository.get(db, showtime_id)
    if row is None:
        raise resource_not_found("Suất chiếu")
    return row


# ---- Đọc (công khai) -------------------------------------------------------------------


def _local_day_range(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=LOCAL_TZ)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def list_showtimes(
    db: Session,
    *,
    page_params: PageParams,
    movie_id: int | None,
    cinema_id: int | None,
    day: date | None,
    format: ScreenFormat | None,
    status: ShowtimeStatus | None,
    include_past: bool,
) -> Page[ShowtimeOut]:
    """Mặc định chỉ suất `scheduled` chưa bắt đầu (trang chọn suất của khách)."""
    auditorium_ids = (
        cinemas_service.auditorium_ids_of_cinema(db, cinema_id) if cinema_id is not None else None
    )
    starts_from, starts_before = _local_day_range(day) if day else (None, None)
    if not include_past:
        now = _now()
        starts_from = max(starts_from, now) if starts_from else now
    rows, total = showtimes_repository.list_page(
        db,
        page_params,
        movie_id=movie_id,
        auditorium_ids=auditorium_ids,
        starts_from=starts_from,
        starts_before=starts_before,
        format=format.value if format else None,
        status=status.value if status else None,
    )
    return Page(
        items=_views(db, rows), page=page_params.page, page_size=page_params.page_size, total=total
    )


def get_showtime(db: Session, showtime_id: int) -> ShowtimeOut:
    return _view(db, _get_or_404(db, showtime_id))


def get_seat_map(db: Session, showtime_id: int) -> ShowtimeSeatMapOut:
    """Sơ đồ ghế của suất kèm trạng thái và giá chốt từng ghế. Ghế giữ quá hạn hiển thị
    `available` (PRD BR2)."""
    showtime = _get_or_404(db, showtime_id)
    seats = cinemas_service.seats_by_id(db, showtime.auditorium_id)
    now = _now()

    entries = []
    for item in showtimes_repository.list_seats(db, showtime_id):
        seat = seats[item.seat_id]
        status = item.status
        if status == ShowtimeSeatStatus.HELD and item.held_until and item.held_until < now:
            status = ShowtimeSeatStatus.AVAILABLE.value
        entries.append((seat, status, item.price))
    entries.sort(key=lambda e: (len(e[0].row_label), e[0].row_label, e[0].col_number))

    rows: list[ShowtimeSeatRowOut] = []
    for seat, status, price in entries:
        if not rows or rows[-1].row_label != seat.row_label:
            rows.append(ShowtimeSeatRowOut(row_label=seat.row_label, seats=[]))
        rows[-1].seats.append(
            ShowtimeSeatOut(
                seat_id=seat.id,
                col_number=seat.col_number,
                seat_type=SeatType(seat.seat_type),
                status=status,
                price=price,
            )
        )
    return ShowtimeSeatMapOut(showtime=_view(db, showtime), rows=rows)


# ---- Ghi (admin, quyền showtime.manage) ------------------------------------------------


def _check_schedule(
    db: Session,
    *,
    movie: MovieRow,
    auditorium_id: int,
    starts_at: datetime,
    exclude_id: int | None = None,
) -> tuple[AuditoriumInfo, datetime]:
    """Kiểm phòng, thời điểm, khoảng chiếu của phim và trùng lịch; trả (phòng, giờ kết thúc).
    Khoá dòng phòng chiếu trước khi kiểm trùng để hai admin không cùng xếp vào một khoảng."""
    auditorium = cinemas_service.active_auditorium(db, auditorium_id)
    if auditorium is None:
        raise resource_not_found("Phòng chiếu")

    starts_at = starts_at.astimezone(UTC)
    if starts_at <= _now():
        raise _field_error("starts_at", "Giờ bắt đầu phải ở tương lai.")
    local_day = starts_at.astimezone(LOCAL_TZ).date()
    if movie.release_date and local_day < movie.release_date:
        raise _field_error("starts_at", "Suất chiếu trước ngày khởi chiếu của phim.")
    if movie.end_date and local_day > movie.end_date:
        raise _field_error("starts_at", "Suất chiếu sau ngày kết thúc chiếu của phim.")
    ends_at = starts_at + timedelta(minutes=movie.duration_minutes)

    cinemas_service.lock_auditorium(db, auditorium_id)
    cleaning = timedelta(minutes=auditorium.cleaning_minutes)
    conflicts = showtimes_repository.find_overlapping(
        db,
        auditorium_id=auditorium_id,
        block_start=starts_at,
        block_end=ends_at + cleaning,
        cleaning=cleaning,
        exclude_id=exclude_id,
    )
    if conflicts:
        db.rollback()
        raise showtime_conflict(conflicts)
    return auditorium, ends_at


def _active_seats_or_409(db: Session, auditorium_id: int) -> list[SeatRow]:
    seats = cinemas_service.active_seats(db, auditorium_id)
    if not seats:
        db.rollback()
        raise invalid_state("Phòng chiếu chưa có sơ đồ ghế, hãy lưu sơ đồ trước khi xếp suất.")
    return seats


def create_showtime(
    db: Session, *, actor_id: int, body: ShowtimeCreate, ip: str | None
) -> ShowtimeOut:
    movie = movies_service.active_movie(db, body.movie_id)
    if movie is None:
        raise resource_not_found("Phim")
    starts_at = body.starts_at.astimezone(UTC)
    _, ends_at = _check_schedule(
        db, movie=movie, auditorium_id=body.auditorium_id, starts_at=starts_at
    )
    seats = _active_seats_or_409(db, body.auditorium_id)

    showtime_id = showtimes_repository.create(
        db,
        {
            "movie_id": movie.id,
            "auditorium_id": body.auditorium_id,
            "starts_at": starts_at,
            "ends_at": ends_at,
            "format": body.format,
            "base_price": body.base_price,
        },
    )
    showtimes_repository.insert_seats(
        db,
        showtime_id,
        _priced_seats(
            db,
            starts_at=starts_at,
            format=body.format.value,
            base_price=body.base_price,
            seats=seats,
        ),
    )
    showtime = expect(showtimes_repository.get(db, showtime_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="showtime.create",
        entity_type="showtimes",
        entity_id=showtime_id,
        after={**snapshot(showtime), "seat_count": len(seats)},
        ip=ip,
    )
    db.commit()
    return _view(db, showtime)


def _ensure_editable(db: Session, showtime: ShowtimeRow) -> None:
    if showtime.status == ShowtimeStatus.CANCELLED:
        raise invalid_state("Suất chiếu đã bị huỷ.")
    if showtime.starts_at <= _now():
        raise invalid_state("Suất chiếu đã bắt đầu, không sửa được.")
    taken = showtimes_repository.count_taken(db, showtime.id, _now())
    if taken:
        raise invalid_state(f"Suất đã có {taken} ghế được bán hoặc đang giữ, không sửa được.")


def update_showtime(
    db: Session, *, actor_id: int, showtime_id: int, body: ShowtimeUpdate, ip: str | None
) -> ShowtimeOut:
    """Đổi giờ, phòng, định dạng, giá gốc. Tồn kho ghế được sinh lại và tính giá lại."""
    before = _get_or_404(db, showtime_id)
    _ensure_editable(db, before)
    movie = expect(movies_service.active_movie(db, before.movie_id), "Phim của suất đã bị xoá")

    auditorium_id = body.auditorium_id or before.auditorium_id
    starts_at = (body.starts_at or before.starts_at).astimezone(UTC)
    format = body.format.value if body.format else before.format
    base_price = body.base_price if body.base_price is not None else before.base_price

    _, ends_at = _check_schedule(
        db, movie=movie, auditorium_id=auditorium_id, starts_at=starts_at, exclude_id=showtime_id
    )
    seats = _active_seats_or_409(db, auditorium_id)
    changes = {
        "auditorium_id": auditorium_id,
        "starts_at": starts_at,
        "ends_at": ends_at,
        "format": format,
        "base_price": base_price,
    }
    if not showtimes_repository.update_fields(db, showtime_id, body.row_version, changes):
        db.rollback()
        raise version_conflict()
    showtimes_repository.delete_seats(db, showtime_id)
    showtimes_repository.insert_seats(
        db,
        showtime_id,
        _priced_seats(db, starts_at=starts_at, format=format, base_price=base_price, seats=seats),
    )
    showtime = expect(showtimes_repository.get(db, showtime_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="showtime.update",
        entity_type="showtimes",
        entity_id=showtime_id,
        before=snapshot(before),
        after=snapshot(showtime),
        ip=ip,
    )
    db.commit()
    return _view(db, showtime)


def cancel_showtime(
    db: Session, *, actor_id: int, showtime_id: int, body: ShowtimeCancel, ip: str | None
) -> ShowtimeOut:
    """Huỷ suất chưa kết thúc. Phòng được giải phóng cho suất khác ngay. Trong cùng transaction:
    đơn đang giữ ghế bị huỷ, đơn đã thanh toán được hoàn toàn bộ (PRD F4.5)."""
    from app.modules.bookings import refund_service  # import trễ: bookings phụ thuộc showtimes

    before = _get_or_404(db, showtime_id)
    if before.status == ShowtimeStatus.CANCELLED:
        raise invalid_state("Suất chiếu đã bị huỷ trước đó.")
    if before.ends_at <= _now():
        raise invalid_state("Suất chiếu đã kết thúc, không huỷ được.")
    if not showtimes_repository.update_fields(
        db, showtime_id, body.row_version, {"status": ShowtimeStatus.CANCELLED}
    ):
        db.rollback()
        raise version_conflict()
    refunds = refund_service.refund_cancelled_showtime(
        db, showtime_id=showtime_id, actor_id=actor_id
    )
    showtime = expect(showtimes_repository.get(db, showtime_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="showtime.cancel",
        entity_type="showtimes",
        entity_id=showtime_id,
        before=snapshot(before),
        after={**snapshot(showtime), "reason": body.reason, **refunds},
        ip=ip,
    )
    db.commit()
    return _view(db, showtime)


# ---- Bảng giá --------------------------------------------------------------------------

_NULLABLE_RULE_FIELDS = {"seat_type", "day_type", "format", "time_from", "time_to"}


def _rule_view(rule: PriceRuleRow) -> PriceRuleOut:
    return PriceRuleOut.model_validate(rule, from_attributes=True)


def _rule_or_404(db: Session, rule_id: int) -> PriceRuleRow:
    rule = showtimes_repository.get_price_rule(db, rule_id)
    if rule is None:
        raise resource_not_found("Quy tắc giá")
    return rule


def list_price_rules(db: Session) -> list[PriceRuleOut]:
    return [_rule_view(r) for r in showtimes_repository.list_price_rules(db, active_only=False)]


def create_price_rule(
    db: Session, *, actor_id: int, body: PriceRuleCreate, ip: str | None
) -> PriceRuleOut:
    rule_id = showtimes_repository.create_price_rule(db, body.model_dump())
    rule = expect(showtimes_repository.get_price_rule(db, rule_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="price_rule.create",
        entity_type="price_rules",
        entity_id=rule_id,
        after=snapshot(rule),
        ip=ip,
    )
    db.commit()
    return _rule_view(rule)


def _sent_fields(body: BaseModel, nullable: set[str]) -> dict[str, Any]:
    return {
        key: value
        for key, value in body.model_dump(exclude_unset=True).items()
        if value is not None or key in nullable
    }


def update_price_rule(
    db: Session, *, actor_id: int, rule_id: int, body: PriceRuleUpdate, ip: str | None
) -> PriceRuleOut:
    """Chỉ ảnh hưởng suất tạo/sửa sau này; giá đã chốt của suất cũ giữ nguyên (PRD F4.4)."""
    before = _rule_or_404(db, rule_id)
    changes = _sent_fields(body, _NULLABLE_RULE_FIELDS)
    time_from = changes.get("time_from", before.time_from)
    if time_from is not None and time_from == changes.get("time_to", before.time_to):
        raise _field_error("time_to", "Khung giờ rỗng: time_from bằng time_to.")
    if changes:
        showtimes_repository.update_price_rule(db, rule_id, changes)
    rule = expect(showtimes_repository.get_price_rule(db, rule_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="price_rule.update",
        entity_type="price_rules",
        entity_id=rule_id,
        before=snapshot(before),
        after=snapshot(rule),
        ip=ip,
    )
    db.commit()
    return _rule_view(rule)


def delete_price_rule(db: Session, *, actor_id: int, rule_id: int, ip: str | None) -> None:
    rule = _rule_or_404(db, rule_id)
    showtimes_repository.delete_price_rule(db, rule_id)
    record_audit(
        db,
        actor_id=actor_id,
        action="price_rule.delete",
        entity_type="price_rules",
        entity_id=rule_id,
        before=snapshot(rule),
        ip=ip,
    )
    db.commit()


# ---- Ngày lễ ---------------------------------------------------------------------------


def _holiday_view(row: HolidayRow) -> HolidayOut:
    return HolidayOut(day=row.day, name=row.name)


def list_holidays(db: Session, *, year: int | None) -> list[HolidayOut]:
    return [_holiday_view(h) for h in showtimes_repository.list_holidays(db, year=year)]


def create_holiday(db: Session, *, actor_id: int, body: HolidayIn, ip: str | None) -> HolidayOut:
    duplicate = duplicate_resource("day", "Ngày này đã có trong danh sách ngày lễ.")
    if showtimes_repository.holiday_exists(db, body.day):
        raise duplicate
    try:
        showtimes_repository.create_holiday(db, body.day, body.name)
    except IntegrityError as exc:
        db.rollback()
        raise duplicate from exc
    record_audit(
        db,
        actor_id=actor_id,
        action="holiday.create",
        entity_type="holidays",
        entity_id=body.day.isoformat(),
        after={"day": body.day.isoformat(), "name": body.name},
        ip=ip,
    )
    db.commit()
    return HolidayOut(day=body.day, name=body.name)


def delete_holiday(db: Session, *, actor_id: int, day: date, ip: str | None) -> None:
    if not showtimes_repository.delete_holiday(db, day):
        db.rollback()
        raise resource_not_found("Ngày lễ")
    record_audit(
        db,
        actor_id=actor_id,
        action="holiday.delete",
        entity_type="holidays",
        entity_id=day.isoformat(),
        ip=ip,
    )
    db.commit()


# ---- Giữ / nhả ghế, dùng bởi module bookings (task 4.2) --------------------------------


@dataclass(frozen=True)
class ReservedSeat:
    showtime_seat_id: int
    seat_id: int
    row_label: str
    col_number: int
    seat_type: str
    status: str
    price: Decimal


def bookable_showtime(db: Session, showtime_id: int) -> ShowtimeRow:
    """Suất còn bán được: đã lên lịch và chưa bắt đầu (PRD BR4)."""
    showtime = _get_or_404(db, showtime_id)
    if showtime.status != ShowtimeStatus.SCHEDULED:
        raise invalid_state("Suất chiếu đã bị huỷ.")
    if showtime.starts_at <= _now():
        raise invalid_state("Suất chiếu đã bắt đầu, không bán vé nữa.")
    return showtime


def hold_seats(
    db: Session,
    *,
    showtime_id: int,
    seat_ids: list[int],
    reservation_id: int,
    hold_until: datetime,
) -> None:
    """Giữ đủ các ghế cho đơn hoặc raise (caller rollback cả transaction, SPEC mục 6).

    Ghế không thuộc suất -> 422; có ghế đã bị giữ/bán -> 409 SEAT_TAKEN kèm danh sách ghế đó.
    Deadlock hoặc hết thời gian chờ khoá của InnoDB cũng là tranh ghế -> 409 SEAT_TAKEN.
    """
    unknown = sorted(set(seat_ids) - showtimes_repository.known_seat_ids(db, showtime_id, seat_ids))
    if unknown:
        raise validation_error(
            "Ghế không thuộc suất chiếu này.",
            [
                {
                    "location": ["body", "seat_ids"],
                    "message": f"Không có ghế {unknown}",
                    "type": "not_found",
                }
            ],
        )
    now = _now()
    try:
        held = showtimes_repository.hold_seats(
            db,
            showtime_id=showtime_id,
            seat_ids=seat_ids,
            reservation_id=reservation_id,
            now=now,
            hold_until=hold_until,
        )
    except OperationalError as exc:  # 1213 deadlock, 1205 lock wait timeout
        db.rollback()
        raise seat_taken(sorted(seat_ids)) from exc
    if held < len(seat_ids):
        db.rollback()
        taken = showtimes_repository.unavailable_seat_ids(db, showtime_id, seat_ids, now)
        raise seat_taken(taken or sorted(seat_ids))


def release_seats(db: Session, reservation_id: int) -> list[int]:
    """Nhả ghế đơn còn giữ, trả danh sách ghế đã nhả (caller commit rồi gọi `notify_seats`)."""
    return showtimes_repository.release_held_seats(db, reservation_id)


def reserved_seats(db: Session, showtime_id: int, reservation_id: int) -> list[ReservedSeat]:
    rows = showtimes_repository.seats_of_reservation(db, reservation_id)
    if not rows:
        return []
    showtime = _get_or_404(db, showtime_id)
    seats = cinemas_service.seats_by_id(db, showtime.auditorium_id)
    result = [
        ReservedSeat(
            showtime_seat_id=r.id,
            seat_id=r.seat_id,
            row_label=seats[r.seat_id].row_label,
            col_number=seats[r.seat_id].col_number,
            seat_type=seats[r.seat_id].seat_type,
            status=r.status,
            price=r.price,
        )
        for r in rows
    ]
    result.sort(key=lambda s: (len(s.row_label), s.row_label, s.col_number))
    return result


def notify_seats(showtime_id: int, status: str, seat_ids: list[int]) -> None:
    """Phát trạng thái ghế lên WebSocket. Chỉ gọi sau khi transaction đã commit."""
    realtime.hub.publish(showtime_id, status, seat_ids)


def seat_statuses(db: Session, showtime_id: int) -> list[dict[str, Any]]:
    """Ảnh chụp trạng thái mọi ghế của suất cho kết nối WebSocket mới."""
    _get_or_404(db, showtime_id)
    now = _now()
    result = []
    for item in showtimes_repository.list_seats(db, showtime_id):
        status = item.status
        if status == ShowtimeSeatStatus.HELD and item.held_until and item.held_until < now:
            status = ShowtimeSeatStatus.AVAILABLE.value
        result.append({"seat_id": item.seat_id, "status": status})
    return result


@dataclass(frozen=True)
class SoldSeat:
    showtime_seat_id: int
    seat_id: int
    price: Decimal


def sell_seats(db: Session, reservation_id: int) -> list[SoldSeat]:
    """Bán các ghế đơn đang giữ (trong transaction của caller). Rỗng nghĩa là không bán được."""
    return [
        SoldSeat(showtime_seat_id=r.id, seat_id=r.seat_id, price=r.price)
        for r in showtimes_repository.sell_held_seats(db, reservation_id, _now())
    ]


def held_seat_count(db: Session, reservation_id: int) -> int:
    return sum(
        1
        for r in showtimes_repository.seats_of_reservation(db, reservation_id)
        if r.status == ShowtimeSeatStatus.HELD
    )


def release_sold_seats(db: Session, showtime_seat_ids: list[int]) -> list[int]:
    """Ghế của vé đã hoàn/đổi trở lại trạng thái trống (không commit)."""
    return showtimes_repository.release_sold_seats(db, showtime_seat_ids)
