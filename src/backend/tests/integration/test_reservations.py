"""Giữ ghế, đơn đặt vé, combo, voucher, realtime (PRD F5.1–F5.3, SPEC mục 6, task 4.1–4.3)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest

from app.common.enums import SeatType, ShowtimeStatus, UserRole
from app.core.constants import LOCAL_TZ
from app.models import Reservation, Showtime, ShowtimeSeat, Voucher
from app.modules.bookings import service as bookings_service
from tests.integration import factories as f


API = "/api/v1"


@pytest.fixture
def show(client, db, admin_headers, cinema):
    """Suất 10:00 ngày mai, phòng 2 hàng x 3 ghế (hàng B là VIP), giá gốc 75.000."""
    room = f.make_auditorium(db, cinema, rows="AB", cols=3)
    for seat in room.seats:
        if seat.row_label == "B":
            seat.seat_type = SeatType.VIP
    db.commit()
    movie = f.make_movie(db, "Phim đặt vé")
    starts = datetime.combine(
        datetime.now(LOCAL_TZ).date() + timedelta(days=1), time(10), tzinfo=LOCAL_TZ
    )
    res = client.post(
        f"{API}/showtimes",
        json={
            "movie_id": movie.id,
            "auditorium_id": room.id,
            "starts_at": starts.isoformat(),
            "base_price": 75000,
        },
        headers=admin_headers,
    )
    assert res.status_code == 201, res.text
    data = client.get(f"{API}/showtimes/{res.json()['id']}/seats").json()
    seat_ids = {
        f"{row['row_label']}{s['col_number']}": s["seat_id"]
        for row in data["rows"]
        for s in row["seats"]
    }
    return {"id": res.json()["id"], "seats": seat_ids, "room": room}


@pytest.fixture
def customer(make_user, login):
    return login(make_user(UserRole.CUSTOMER))


@pytest.fixture
def other_customer(make_user, login):
    return login(make_user(UserRole.CUSTOMER))


def _reserve(client, headers, show, *labels, **extra):
    body = {
        "showtime_id": show["id"],
        "seat_ids": [show["seats"][label] for label in labels],
        **extra,
    }
    return client.post(f"{API}/reservations", json=body, headers=headers)


def _statuses(client, show):
    data = client.get(f"{API}/showtimes/{show['id']}/seats").json()
    return {
        f"{r['row_label']}{s['col_number']}": s["status"] for r in data["rows"] for s in r["seats"]
    }


def test_hold_seats_creates_pending_reservation(client, customer, show):
    res = _reserve(client, customer, show, "A1", "B2")
    assert res.status_code == 201, res.text
    r = res.json()
    assert (r["status"], r["channel"]) == ("pending", "online")
    assert [(s["row_label"], s["col_number"], s["price"]) for s in r["seats"]] == [
        ("A", 1, 75000),
        ("B", 2, 75000),
    ]
    assert (r["subtotal"], r["discount"], r["total"]) == (150000, 0, 150000)
    assert 590 <= r["seconds_left"] <= 600
    assert len(r["code"]) == 10 and r["showtime"]["movie_title"] == "Phim đặt vé"

    statuses = _statuses(client, show)
    assert statuses["A1"] == statuses["B2"] == "held" and statuses["A2"] == "available"
    assert client.get(f"{API}/showtimes/{show['id']}").json()["available_seats"] == 4


def test_seat_taken_is_atomic(client, customer, other_customer, show):
    assert _reserve(client, customer, show, "A1").status_code == 201
    res = _reserve(client, other_customer, show, "A2", "A1", "A3")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "SEAT_TAKEN"
    assert res.json()["error"]["details"] == {"seat_ids": [show["seats"]["A1"]]}
    # Không giữ "một phần": A2, A3 vẫn trống, đơn thất bại không được lưu.
    statuses = _statuses(client, show)
    assert (statuses["A2"], statuses["A3"]) == ("available", "available")
    assert client.get(f"{API}/reservations", headers=other_customer).json()["total"] == 0


def test_request_validation(client, customer, show, db, cinema):
    assert _reserve(client, {}, show, "A1").status_code == 401
    body = {"showtime_id": show["id"], "seat_ids": list(range(1, 10))}
    assert client.post(f"{API}/reservations", json=body, headers=customer).status_code == 422
    body = {"showtime_id": show["id"], "seat_ids": [show["seats"]["A1"]] * 2}
    assert client.post(f"{API}/reservations", json=body, headers=customer).status_code == 422
    other_room = f.make_auditorium(db, cinema, name="Phòng khác", rows="C", cols=1)
    body = {"showtime_id": show["id"], "seat_ids": [other_room.seats[0].id]}
    res = client.post(f"{API}/reservations", json=body, headers=customer)
    assert res.status_code == 422
    assert res.json()["error"]["details"][0]["location"] == ["body", "seat_ids"]
    body = {"showtime_id": 9999, "seat_ids": [1]}
    assert client.post(f"{API}/reservations", json=body, headers=customer).status_code == 404


def test_cannot_book_cancelled_or_started_showtime(client, db, customer, show):
    showtime = db.get(Showtime, show["id"])
    showtime.starts_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    res = _reserve(client, customer, show, "A1")
    assert res.status_code == 409 and res.json()["error"]["code"] == "INVALID_STATE"
    showtime.starts_at = datetime.now(UTC) + timedelta(days=1)
    showtime.status = ShowtimeStatus.CANCELLED
    db.commit()
    assert _reserve(client, customer, show, "A1").status_code == 409


def test_pending_reservation_limit_per_user(client, customer, show):
    assert _reserve(client, customer, show, "A1").status_code == 201
    assert _reserve(client, customer, show, "A2").status_code == 201
    res = _reserve(client, customer, show, "A3")
    assert res.status_code == 409
    assert res.json()["error"] == {
        "code": "RESERVATION_LIMIT",
        "message": "Bạn đang giữ ghế ở 2 đơn chưa thanh toán; hãy thanh toán hoặc huỷ bớt.",
        "details": {"max_pending": 2},
    }


def test_cancel_releases_seats_and_hides_from_others(client, customer, other_customer, show):
    reservation = _reserve(client, customer, show, "A1", "A2").json()
    url = f"{API}/reservations/{reservation['id']}"

    assert client.get(url, headers=other_customer).status_code == 404
    assert client.post(f"{url}/cancel", headers=other_customer).status_code == 404

    res = client.post(f"{url}/cancel", headers=customer)
    assert res.status_code == 200
    assert (res.json()["status"], res.json()["seats"], res.json()["total"]) == (
        "cancelled",
        [],
        150000,
    )
    assert _statuses(client, show)["A1"] == "available"
    assert _reserve(client, other_customer, show, "A1").status_code == 201
    res = client.post(f"{url}/cancel", headers=customer)
    assert res.status_code == 409 and res.json()["error"]["code"] == "INVALID_STATE"


def _expire(db, reservation_id):
    past = datetime.now(UTC) - timedelta(seconds=1)
    db.get(Reservation, reservation_id).expires_at = past
    for seat in db.query(ShowtimeSeat).filter_by(reservation_id=reservation_id):
        seat.held_until = past
    db.commit()


def test_expired_hold_is_free_and_job_closes_reservation(
    client, db, customer, other_customer, show
):
    first = _reserve(client, customer, show, "A1", "A2").json()
    _expire(db, first["id"])

    # BR2: ghế giữ quá hạn coi như trống ngay, kể cả khi job chưa chạy.
    assert _statuses(client, show)["A1"] == "available"
    second = _reserve(client, other_customer, show, "A1")
    assert second.status_code == 201, second.text

    assert bookings_service.expire_overdue(db) == 1
    assert bookings_service.expire_overdue(db) == 0
    expired = client.get(f"{API}/reservations/{first['id']}", headers=customer).json()
    assert expired["status"] == "expired"
    # A1 thuộc đơn mới nên không bị nhả; A2 được nhả.
    statuses = _statuses(client, show)
    assert (statuses["A1"], statuses["A2"]) == ("held", "available")


def test_get_closes_overdue_reservation_lazily(client, db, customer, show):
    reservation = _reserve(client, customer, show, "A1").json()
    _expire(db, reservation["id"])
    res = client.get(f"{API}/reservations/{reservation['id']}", headers=customer)
    assert (res.json()["status"], res.json()["seconds_left"]) == ("expired", None)


def test_combos_and_voucher_totals_and_usage(
    client, db, admin_headers, customer, other_customer, show
):
    combo = client.post(
        f"{API}/combos", json={"name": "Combo đôi", "price": 99000}, headers=admin_headers
    ).json()
    voucher = client.post(
        f"{API}/vouchers",
        json={
            "code": "giam10",
            "discount_type": "percent",
            "discount_value": 10,
            "max_discount": 20000,
            "min_subtotal": 100000,
            "usage_limit": 1,
        },
        headers=admin_headers,
    )
    assert voucher.status_code == 201, voucher.text
    assert voucher.json()["code"] == "GIAM10"

    extra = {"combos": [{"combo_id": combo["id"], "quantity": 2}], "voucher_code": "giam10"}
    res = _reserve(client, customer, show, "A1", **extra)
    assert res.status_code == 201, res.text
    r = res.json()
    # 75.000 + 2 x 99.000 = 273.000; giảm 10% = 27.300 nhưng trần 20.000.
    assert (r["subtotal"], r["discount"], r["total"], r["voucher_code"]) == (
        273000,
        20000,
        253000,
        "GIAM10",
    )
    assert r["combos"] == [
        {
            "combo_id": combo["id"],
            "name": "Combo đôi",
            "quantity": 2,
            "unit_price": 99000,
            "line_total": 198000,
        }
    ]

    # Hết lượt: đơn thứ hai bị từ chối và ghế không bị giữ.
    res = _reserve(client, other_customer, show, "A2", "A3", voucher_code="GIAM10")
    assert res.status_code == 422
    assert res.json()["error"]["details"] == {"reason": "exhausted"}
    assert _statuses(client, show)["A2"] == "available"

    # Huỷ đơn đầu thì lượt dùng được trả lại.
    client.post(f"{API}/reservations/{r['id']}/cancel", headers=customer)
    assert db.query(Voucher).one().used_count == 0
    res = _reserve(client, other_customer, show, "B1", "B2", voucher_code="GIAM10")
    assert res.status_code == 201 and res.json()["discount"] == 15000


def test_voucher_rules_and_check_endpoint(client, admin_headers, customer):
    now = datetime.now(UTC)
    vouchers = [
        {
            "code": "SAP-TOI",
            "discount_type": "amount",
            "discount_value": 10000,
            "valid_from": (now + timedelta(days=1)).isoformat(),
        },
        {
            "code": "HET-HAN",
            "discount_type": "amount",
            "discount_value": 10000,
            "valid_to": (now - timedelta(seconds=1)).isoformat(),
        },
        {
            "code": "TOI-THIEU",
            "discount_type": "amount",
            "discount_value": 50000,
            "min_subtotal": 200000,
        },
        {"code": "TAT", "discount_type": "amount", "discount_value": 1, "is_active": False},
        {"code": "LON", "discount_type": "amount", "discount_value": 999999},
    ]
    for body in vouchers:
        assert client.post(f"{API}/vouchers", json=body, headers=admin_headers).status_code == 201

    def check(code, subtotal=150000):
        return client.post(
            f"{API}/vouchers/check", json={"code": code, "subtotal": subtotal}, headers=customer
        )

    for code, reason in (
        ("SAP-TOI", "not_started"),
        ("HET-HAN", "expired"),
        ("TAT", "inactive"),
        ("KHONGCO", "not_found"),
    ):
        res = check(code)
        assert res.status_code == 422 and res.json()["error"]["details"]["reason"] == reason, code
    assert check("TOI-THIEU").json()["error"]["details"] == {
        "reason": "min_subtotal",
        "min_subtotal": 200000.0,
    }
    assert check("toi-thieu", 200000).json() == {
        "code": "TOI-THIEU",
        "subtotal": 200000,
        "discount": 50000,
        "total": 150000,
    }
    assert check("LON").json()["total"] == 0  # giảm không vượt tạm tính

    bad = [
        {"code": "X1", "discount_type": "percent", "discount_value": 150},
        {"code": "x", "discount_type": "amount", "discount_value": 1},
        {
            "code": "X2",
            "discount_type": "amount",
            "discount_value": 1,
            "valid_from": "2030-01-02T00:00:00Z",
            "valid_to": "2030-01-01T00:00:00Z",
        },
    ]
    for body in bad:
        assert (
            client.post(f"{API}/vouchers", json=body, headers=admin_headers).status_code == 422
        ), body
    res = client.post(f"{API}/vouchers", json=vouchers[0], headers=admin_headers)
    assert res.status_code == 409
    assert client.post(f"{API}/vouchers", json=vouchers[0], headers=customer).status_code == 403

    voucher = next(
        v for v in client.get(f"{API}/vouchers", headers=admin_headers).json() if v["code"] == "TAT"
    )
    res = client.patch(
        f"{API}/vouchers/{voucher['id']}",
        json={"is_active": True, "row_version": 1},
        headers=admin_headers,
    )
    assert res.status_code == 200 and res.json()["is_active"] is True
    assert (
        client.patch(
            f"{API}/vouchers/{voucher['id']}",
            json={"is_active": False, "row_version": 1},
            headers=admin_headers,
        ).status_code
        == 409
    )


def test_combo_admin_and_inactive_combo(client, admin_headers, customer, show):
    combo = client.post(
        f"{API}/combos", json={"name": "Bắp lớn", "price": 55000}, headers=admin_headers
    ).json()
    assert (
        client.post(
            f"{API}/combos", json={"name": "bắp LỚN", "price": 1}, headers=admin_headers
        ).status_code
        == 409
    )
    assert [c["name"] for c in client.get(f"{API}/combos").json()] == ["Bắp lớn"]

    res = client.patch(
        f"{API}/combos/{combo['id']}",
        json={"is_active": False, "row_version": 1},
        headers=admin_headers,
    )
    assert res.status_code == 200
    assert client.get(f"{API}/combos").json() == []
    assert len(client.get(f"{API}/combos/all", headers=admin_headers).json()) == 1

    res = _reserve(client, customer, show, "A1", combos=[{"combo_id": combo["id"], "quantity": 1}])
    assert res.status_code == 422
    assert _statuses(client, show)["A1"] == "available"


def test_staff_and_admin_visibility(
    client, db, make_user, login, admin_headers, customer, show, cinema
):
    reservation = _reserve(client, customer, show, "A1").json()
    url = f"{API}/reservations/{reservation['id']}"
    own_staff = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    other_cinema = f.make_cinema(db, "Rạp xa")
    foreign_staff = login(make_user(UserRole.STAFF, cinema_id=other_cinema.id))
    assert client.get(url, headers=own_staff).status_code == 200
    assert client.get(url, headers=foreign_staff).status_code == 404
    assert client.get(url, headers=admin_headers).status_code == 200
    assert client.post(f"{url}/cancel", headers=own_staff).status_code == 403

    mine = client.get(f"{API}/reservations", params={"status": "pending"}, headers=customer).json()
    assert [r["id"] for r in mine["items"]] == [reservation["id"]]


def test_websocket_pushes_seat_changes(client, customer, show):
    with client.websocket_connect(f"{API}/ws/showtimes/{show['id']}") as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot" and len(snapshot["seats"]) == 6
        reservation = _reserve(client, customer, show, "A3", "A1").json()
        event = ws.receive_json()
        assert event == {
            "type": "seats",
            "showtime_id": show["id"],
            "status": "held",
            "seat_ids": sorted([show["seats"]["A1"], show["seats"]["A3"]]),
        }
        client.post(f"{API}/reservations/{reservation['id']}/cancel", headers=customer)
        assert ws.receive_json()["status"] == "available"


def test_websocket_unknown_showtime_closes(client):
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(f"{API}/ws/showtimes/9999") as ws,
    ):
        ws.receive_json()
    assert exc.value.code == 4404
