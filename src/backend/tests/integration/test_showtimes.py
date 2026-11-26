"""Suất chiếu, tồn kho ghế, bảng giá, ngày lễ (PRD F4, task 3.1–3.3)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest

from app.common.enums import SeatType, ShowtimeSeatStatus, UserRole
from app.core.constants import LOCAL_TZ
from app.models import AuditLog, Seat, Showtime, ShowtimeSeat
from tests.integration import factories as f


API = "/api/v1"


def local_at(days: int, hour: int, minute: int = 0, *, weekday: int | None = None) -> datetime:
    """Mốc giờ Việt Nam sau `days` ngày (hoặc thứ `weekday` gần nhất sau đó, 5 = thứ Bảy)."""
    day = datetime.now(LOCAL_TZ).date() + timedelta(days=days)
    if weekday is not None:
        day += timedelta(days=(weekday - day.weekday()) % 7)
    return datetime.combine(day, time(hour, minute), tzinfo=LOCAL_TZ)


@pytest.fixture
def room(db, cinema):
    """Phòng 2 hàng x 3 ghế; hàng B là VIP. Dọn phòng 15 phút (mặc định)."""
    room = f.make_auditorium(db, cinema, rows="AB", cols=3)
    for seat in room.seats:
        if seat.row_label == "B":
            seat.seat_type = SeatType.VIP
    db.commit()
    return room


@pytest.fixture
def movie(db):
    return f.make_movie(db, "Phim 120 phút", duration_minutes=120)


def _create(client, headers, movie, room, starts_at, **extra):
    body = {
        "movie_id": movie.id,
        "auditorium_id": room.id,
        "starts_at": starts_at.isoformat(),
        "base_price": 75000,
        **extra,
    }
    return client.post(f"{API}/showtimes", json=body, headers=headers)


def test_create_showtime_generates_priced_seat_inventory(client, db, admin_headers, movie, room):
    starts = local_at(1, 19, 30)
    res = _create(client, admin_headers, movie, room, starts)
    assert res.status_code == 201, res.text
    show = res.json()
    assert show["movie"]["title"] == "Phim 120 phút"
    assert show["place"]["auditorium_id"] == room.id
    assert datetime.fromisoformat(show["ends_at"]) - datetime.fromisoformat(show["starts_at"]) == (
        timedelta(minutes=120)
    )
    assert datetime.fromisoformat(show["starts_at"]) == starts
    assert (show["total_seats"], show["available_seats"], show["price_from"]) == (6, 6, 75000)
    assert db.query(ShowtimeSeat).filter_by(showtime_id=show["id"]).count() == 6
    assert db.query(AuditLog).filter_by(action="showtime.create").count() == 1


def test_overlap_includes_cleaning_time(client, admin_headers, movie, room):
    first = _create(client, admin_headers, movie, room, local_at(1, 10)).json()
    # Suất đầu chiếm phòng 10:00 → 12:00 + 15 phút dọn = 12:15.
    for hour, minute in ((12, 10), (8, 0), (9, 50)):
        res = _create(client, admin_headers, movie, room, local_at(1, hour, minute))
        assert res.status_code == 409, (hour, minute)
        assert res.json()["error"]["code"] == "SHOWTIME_CONFLICT"
        assert res.json()["error"]["details"] == {"conflicting_showtime_ids": [first["id"]]}

    # Sát ranh giới hai phía: 12:15 bắt đầu được; 7:45 → 9:45 + 15 = 10:00 cũng được.
    assert _create(client, admin_headers, movie, room, local_at(1, 12, 15)).status_code == 201
    assert _create(client, admin_headers, movie, room, local_at(1, 7, 45)).status_code == 201


def test_create_validation_and_permissions(
    client, db, admin_headers, make_user, login, cinema, movie, room
):
    res = _create(client, admin_headers, movie, room, datetime.now(UTC) - timedelta(minutes=1))
    assert res.status_code == 422
    assert res.json()["error"]["details"][0]["location"] == ["body", "starts_at"]

    res = client.post(
        f"{API}/showtimes",
        json={
            "movie_id": movie.id,
            "auditorium_id": room.id,
            "starts_at": "2030-01-01T10:00:00",
            "base_price": 1,
        },
        headers=admin_headers,
    )
    assert res.status_code == 422  # thiếu múi giờ

    ended = f.make_movie(db, "Đã hết", end_date=datetime.now(LOCAL_TZ).date())
    assert _create(client, admin_headers, ended, room, local_at(2, 10)).status_code == 422
    unreleased = f.make_movie(
        db, "Chưa chiếu", release_date=datetime.now(LOCAL_TZ).date() + timedelta(days=5)
    )
    assert _create(client, admin_headers, unreleased, room, local_at(2, 10)).status_code == 422

    empty_room = f.make_auditorium(db, cinema, name="Phòng trống", rows="", cols=0)
    res = _create(client, admin_headers, movie, empty_room, local_at(1, 10))
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "INVALID_STATE"

    res = client.post(
        f"{API}/showtimes",
        json={
            "movie_id": 999,
            "auditorium_id": room.id,
            "starts_at": local_at(1, 10).isoformat(),
            "base_price": 1,
        },
        headers=admin_headers,
    )
    assert res.status_code == 404

    staff = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    assert _create(client, staff, movie, room, local_at(1, 10)).status_code == 403


def _seat_prices(client, showtime_id):
    data = client.get(f"{API}/showtimes/{showtime_id}/seats").json()
    return {
        (row["row_label"], seat["col_number"]): seat["price"]
        for row in data["rows"]
        for seat in row["seats"]
    }


def test_prices_follow_rules_holidays_and_are_locked(client, admin_headers, movie, room):
    rules = [
        {"name": "Ghế VIP", "seat_type": "vip", "surcharge": 20000},
        {"name": "Cuối tuần", "day_type": "weekend", "surcharge": 10000, "priority": 1},
        {"name": "Ngày lễ", "day_type": "holiday", "surcharge": 30000, "priority": 2},
    ]
    for body in rules:
        assert (
            client.post(f"{API}/price-rules", json=body, headers=admin_headers).status_code == 201
        )

    saturday = local_at(1, 19, weekday=5)
    show = _create(client, admin_headers, movie, room, saturday).json()
    prices = _seat_prices(client, show["id"])
    assert prices[("A", 1)] == 85000 and prices[("B", 1)] == 105000

    # Thứ Bảy tuần sau là ngày lễ: phụ thu ngày lễ (30k) thay cho cuối tuần, không cộng dồn.
    next_saturday = saturday + timedelta(days=7)
    res = client.post(
        f"{API}/holidays",
        json={"day": str(next_saturday.date()), "name": "Lễ thử"},
        headers=admin_headers,
    )
    assert res.status_code == 201
    holiday_show = _create(client, admin_headers, movie, room, next_saturday).json()
    assert _seat_prices(client, holiday_show["id"])[("B", 2)] == 125000

    quote = client.get(
        f"{API}/price-rules/quote",
        params={"base_price": 75000, "starts_at": next_saturday.isoformat(), "seat_type": "vip"},
        headers=admin_headers,
    ).json()
    assert quote["day_type"] == "holiday"
    assert (quote["seat_rule"]["name"], quote["time_rule"]["name"], quote["price"]) == (
        "Ghế VIP",
        "Ngày lễ",
        125000,
    )

    # Sửa bảng giá không đổi giá đã chốt của suất cũ (PRD F4.4).
    vip_rule = next(
        r
        for r in client.get(f"{API}/price-rules", headers=admin_headers).json()
        if r["name"] == "Ghế VIP"
    )
    res = client.patch(
        f"{API}/price-rules/{vip_rule['id']}", json={"surcharge": 50000}, headers=admin_headers
    )
    assert res.status_code == 200
    assert _seat_prices(client, show["id"])[("B", 1)] == 105000


def test_list_filters_and_defaults(client, db, admin_headers, movie, room, cinema):
    other_movie = f.make_movie(db, "Phim khác", duration_minutes=90)
    other_cinema = f.make_cinema(db, "Rạp khác")
    other_room = f.make_auditorium(db, other_cinema)
    tomorrow = _create(client, admin_headers, movie, room, local_at(1, 9)).json()
    _create(client, admin_headers, other_movie, room, local_at(1, 14))
    _create(client, admin_headers, movie, other_room, local_at(2, 9), format="3D")
    cancelled = _create(client, admin_headers, movie, room, local_at(3, 9)).json()
    client.post(
        f"{API}/showtimes/{cancelled['id']}/cancel", json={"row_version": 1}, headers=admin_headers
    )

    def ids(**params):
        res = client.get(f"{API}/showtimes", params=params)
        assert res.status_code == 200, res.text
        return [s["id"] for s in res.json()["items"]]

    assert len(ids()) == 3  # suất huỷ bị ẩn mặc định
    assert len(ids(movie_id=movie.id)) == 2
    assert len(ids(cinema_id=other_cinema.id)) == 1
    assert len(ids(format="3D")) == 1
    assert ids(date=str(local_at(1, 0).date()), cinema_id=cinema.id)[0] == tomorrow["id"]
    assert ids(status="cancelled") == [cancelled["id"]]
    assert ids(cinema_id=9999) == []

    # Suất đã bắt đầu bị ẩn, trừ khi include_past.
    started = db.get(Showtime, tomorrow["id"])
    started.starts_at = datetime.now(UTC) - timedelta(minutes=5)
    db.commit()
    assert tomorrow["id"] not in ids()
    assert tomorrow["id"] in ids(include_past="true")


def test_update_reprices_and_blocks_after_sales(client, db, admin_headers, movie, room):
    show = _create(client, admin_headers, movie, room, local_at(1, 10)).json()
    url = f"{API}/showtimes/{show['id']}"
    client.post(
        f"{API}/price-rules",
        json={"name": "IMAX", "format": "IMAX", "surcharge": 50000},
        headers=admin_headers,
    )

    res = client.patch(
        url,
        json={"format": "IMAX", "starts_at": local_at(1, 15).isoformat(), "row_version": 1},
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    assert (res.json()["format"], res.json()["price_from"], res.json()["row_version"]) == (
        "IMAX",
        125000,
        2,
    )

    assert (
        client.patch(
            url, json={"base_price": 1, "row_version": 1}, headers=admin_headers
        ).status_code
        == 409
    )

    seat = db.query(ShowtimeSeat).filter_by(showtime_id=show["id"]).first()
    seat.status = ShowtimeSeatStatus.SOLD
    db.commit()
    res = client.patch(url, json={"base_price": 1, "row_version": 2}, headers=admin_headers)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "INVALID_STATE"


def test_cancel_frees_room_and_seat_map_shows_expired_hold_as_available(
    client, db, admin_headers, movie, room
):
    show = _create(client, admin_headers, movie, room, local_at(1, 10)).json()
    seats = db.query(ShowtimeSeat).filter_by(showtime_id=show["id"]).order_by(ShowtimeSeat.id).all()
    seats[0].status = ShowtimeSeatStatus.HELD
    seats[0].held_until = datetime.now(UTC) - timedelta(minutes=1)  # hết hạn
    seats[1].status = ShowtimeSeatStatus.HELD
    seats[1].held_until = datetime.now(UTC) + timedelta(minutes=5)
    db.commit()

    data = client.get(f"{API}/showtimes/{show['id']}/seats").json()
    statuses = [s["status"] for row in data["rows"] for s in row["seats"]]
    assert statuses.count("held") == 1 and statuses.count("available") == 5
    assert data["showtime"]["available_seats"] == 5

    url = f"{API}/showtimes/{show['id']}/cancel"
    res = client.post(
        url, json={"row_version": 1, "reason": "Hỏng máy chiếu"}, headers=admin_headers
    )
    assert res.status_code == 200
    assert res.json()["status"] == "cancelled"
    assert client.post(url, json={"row_version": 2}, headers=admin_headers).status_code == 409
    # Phòng được giải phóng: xếp suất khác cùng giờ được.
    assert _create(client, admin_headers, movie, room, local_at(1, 10)).status_code == 201
    log = db.query(AuditLog).filter_by(action="showtime.cancel").one()
    assert log.after["reason"] == "Hỏng máy chiếu"


def test_inactive_seats_are_not_sold(client, db, admin_headers, movie, room):
    db.query(Seat).filter_by(
        auditorium_id=room.id, row_label="A", col_number=1
    ).one().is_active = False
    db.commit()
    show = _create(client, admin_headers, movie, room, local_at(1, 10)).json()
    assert show["total_seats"] == 5


def test_price_rule_and_holiday_admin(client, admin_headers):
    res = client.post(
        f"{API}/price-rules",
        json={"name": "Rỗng", "time_from": "10:00", "time_to": "10:00", "surcharge": 1},
        headers=admin_headers,
    )
    assert res.status_code == 422
    res = client.post(
        f"{API}/price-rules",
        json={"name": "Suất khuya", "time_from": "22:00", "time_to": "02:00", "surcharge": -10000},
        headers=admin_headers,
    )
    assert res.status_code == 201
    rule = res.json()
    assert (rule["time_from"], rule["surcharge"], rule["is_active"]) == ("22:00:00", -10000, True)

    res = client.patch(
        f"{API}/price-rules/{rule['id']}",
        json={"time_to": None, "is_active": False},
        headers=admin_headers,
    )
    assert (res.json()["time_to"], res.json()["is_active"]) == (None, False)
    assert (
        client.delete(f"{API}/price-rules/{rule['id']}", headers=admin_headers).status_code == 204
    )
    assert (
        client.delete(f"{API}/price-rules/{rule['id']}", headers=admin_headers).status_code == 404
    )
    assert client.get(f"{API}/price-rules").status_code == 401

    body = {"day": "2027-01-01", "name": "Tết Dương lịch"}
    assert client.post(f"{API}/holidays", json=body, headers=admin_headers).status_code == 201
    res = client.post(f"{API}/holidays", json=body, headers=admin_headers)
    assert res.status_code == 409 and res.json()["error"]["details"] == {"field": "day"}
    assert client.get(f"{API}/holidays", params={"year": 2027}).json() == [body]
    assert client.get(f"{API}/holidays", params={"year": 2026}).json() == []
    assert client.delete(f"{API}/holidays/2027-01-01", headers=admin_headers).status_code == 204
    assert client.delete(f"{API}/holidays/2027-01-01", headers=admin_headers).status_code == 404
