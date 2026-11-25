"""Rạp, phòng chiếu và template sơ đồ ghế (PRD F3, task 2.2)."""

from __future__ import annotations

from datetime import timedelta

from app.common.enums import UserRole
from app.models import AuditLog, Seat
from tests.integration import factories as f


API = "/api/v1"

LAYOUT = {"rows": ["A", "B", "C", "D"], "cols": 6, "vip_rows": ["C"], "couple_rows": ["D"]}


def _create_cinema(client, headers, name="Cinema Hoàn Kiếm"):
    body = {"name": name, "city": "Hà Nội", "address": "1 Tràng Tiền, Hoàn Kiếm"}
    res = client.post(f"{API}/cinemas", json=body, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def _create_room(client, headers, cinema_id, name="Phòng 1"):
    res = client.post(
        f"{API}/cinemas/{cinema_id}/auditoriums", json={"name": name}, headers=headers
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_cinema_crud_with_version_and_duplicate_name(client, db, admin_headers):
    cinema = _create_cinema(client, admin_headers)
    assert cinema["row_version"] == 1

    res = client.post(
        f"{API}/cinemas",
        json={"name": "cinema hoàn kiếm", "city": "HN", "address": "khác địa chỉ"},
        headers=admin_headers,
    )
    assert res.status_code == 409
    assert res.json()["error"]["details"] == {"field": "name"}

    url = f"{API}/cinemas/{cinema['id']}"
    res = client.patch(url, json={"phone": "0241234567", "row_version": 1}, headers=admin_headers)
    assert res.status_code == 200, res.text
    assert (res.json()["phone"], res.json()["row_version"]) == ("0241234567", 2)
    res = client.patch(url, json={"city": "HCM", "row_version": 1}, headers=admin_headers)
    assert res.status_code == 409

    detail = client.get(url).json()
    assert detail["auditoriums"] == []
    assert db.query(AuditLog).filter_by(action="cinema.update").count() == 1


def test_staff_cannot_manage_cinemas(client, make_user, login, cinema):
    headers = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    res = client.patch(
        f"{API}/cinemas/{cinema.id}", json={"city": "HCM", "row_version": 1}, headers=headers
    )
    assert res.status_code == 403
    res = client.post(
        f"{API}/cinemas/{cinema.id}/auditoriums", json={"name": "P9"}, headers=headers
    )
    assert res.status_code == 403


def test_auditorium_crud(client, admin_headers):
    cinema = _create_cinema(client, admin_headers)
    room = _create_room(client, admin_headers, cinema["id"])
    assert (room["cleaning_minutes"], room["seat_count"]) == (15, 0)

    res = client.post(
        f"{API}/cinemas/{cinema['id']}/auditoriums", json={"name": "phòng 1"}, headers=admin_headers
    )
    assert res.status_code == 409

    res = client.patch(
        f"{API}/auditoriums/{room['id']}",
        json={"name": "Phòng IMAX", "cleaning_minutes": 20, "row_version": 1},
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["name"] == "Phòng IMAX"

    rooms = client.get(f"{API}/cinemas/{cinema['id']}/auditoriums").json()
    assert [r["name"] for r in rooms] == ["Phòng IMAX"]

    assert (
        client.delete(f"{API}/auditoriums/{room['id']}", headers=admin_headers).status_code == 204
    )
    assert client.get(f"{API}/auditoriums/{room['id']}").status_code == 404
    assert client.get(f"{API}/cinemas/{cinema['id']}/auditoriums").json() == []
    assert client.get(f"{API}/cinemas/999/auditoriums").status_code == 404


def test_seat_map_from_layout_then_sync_keeps_seat_ids(client, db, admin_headers):
    cinema = _create_cinema(client, admin_headers)
    room = _create_room(client, admin_headers, cinema["id"])
    url = f"{API}/auditoriums/{room['id']}/seats"

    res = client.put(url, json={"row_version": 1, "layout": LAYOUT}, headers=admin_headers)
    assert res.status_code == 200, res.text
    seat_map = res.json()
    assert seat_map["total_seats"] == 6 * 3 + 3
    assert seat_map["seat_counts"] == {"standard": 12, "vip": 6, "couple": 3}
    assert [r["row_label"] for r in seat_map["rows"]] == ["A", "B", "C", "D"]
    assert seat_map["auditorium"]["row_version"] == 2
    a1_id = seat_map["rows"][0]["seats"][0]["id"]

    # Template mới: bỏ hàng D, A1 thành VIP, thêm ghế C7.
    seats = [
        {"row_label": r, "col_number": c, "seat_type": "vip" if r == "C" else "standard"}
        for r in "ABC"
        for c in range(1, 7)
    ]
    seats[0]["seat_type"] = "vip"
    seats.append({"row_label": "C", "col_number": 7, "seat_type": "vip"})
    res = client.put(url, json={"row_version": 2, "seats": seats}, headers=admin_headers)
    assert res.status_code == 200, res.text
    seat_map = res.json()
    assert seat_map["total_seats"] == 19
    assert seat_map["seat_counts"] == {"standard": 11, "vip": 8, "couple": 0}
    assert seat_map["rows"][0]["seats"][0] == {"id": a1_id, "col_number": 1, "seat_type": "vip"}

    # Ghế hàng D không bị xoá (có thể nằm trong vé cũ), chỉ tắt.
    d_seats = db.query(Seat).filter_by(auditorium_id=room["id"], row_label="D").all()
    assert len(d_seats) == 3 and not any(s.is_active for s in d_seats)

    public = client.get(f"{API}/auditoriums/{room['id']}/seat-map").json()
    assert public == seat_map
    assert client.get(f"{API}/auditoriums/{room['id']}").json()["seat_count"] == 19

    log = db.query(AuditLog).filter_by(action="auditorium.seat_map").order_by(AuditLog.id).all()
    assert log[-1].after == {"seat_count": 19, "inserted": 1, "changed": 1, "deactivated": 3}


def test_seat_map_validation_and_version(client, admin_headers):
    cinema = _create_cinema(client, admin_headers)
    room = _create_room(client, admin_headers, cinema["id"])
    url = f"{API}/auditoriums/{room['id']}/seats"
    seat = {"row_label": "A", "col_number": 1}

    bad_bodies = [
        {"row_version": 1},  # thiếu cả seats lẫn layout
        {"row_version": 1, "seats": [seat], "layout": LAYOUT},  # gửi cả hai
        {"row_version": 1, "seats": [seat, seat]},  # trùng vị trí
        {"row_version": 1, "seats": [{"row_label": "a1", "col_number": 1}]},
        {"row_version": 1, "seats": [{"row_label": "A", "col_number": 41}]},
        {"row_version": 1, "layout": {**LAYOUT, "vip_rows": ["Z"]}},
        {"row_version": 1, "layout": {"rows": ["A", "A"], "cols": 5}},
    ]
    for body in bad_bodies:
        res = client.put(url, json=body, headers=admin_headers)
        assert res.status_code == 422, body

    assert (
        client.put(url, json={"row_version": 1, "seats": [seat]}, headers=admin_headers).status_code
        == 200
    )
    res = client.put(url, json={"row_version": 1, "seats": [seat]}, headers=admin_headers)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "VERSION_CONFLICT"
    assert (
        client.put(
            f"{API}/auditoriums/999/seats",
            json={"row_version": 1, "seats": [seat]},
            headers=admin_headers,
        ).status_code
        == 404
    )


def test_upcoming_showtime_blocks_seat_map_and_deletes(client, db, admin_headers, cinema):
    room = f.make_auditorium(db, cinema)
    movie = f.make_movie(db)
    showtime = f.make_showtime(db, movie, room, starts_in=timedelta(hours=2))

    res = client.put(
        f"{API}/auditoriums/{room.id}/seats",
        json={"row_version": 1, "layout": LAYOUT},
        headers=admin_headers,
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "INVALID_STATE"
    assert client.delete(f"{API}/auditoriums/{room.id}", headers=admin_headers).status_code == 409
    assert client.delete(f"{API}/cinemas/{cinema.id}", headers=admin_headers).status_code == 409

    showtime.status = "cancelled"
    db.commit()
    assert client.delete(f"{API}/cinemas/{cinema.id}", headers=admin_headers).status_code == 204
    # Xoá rạp kéo theo xoá mềm các phòng của rạp.
    assert client.get(f"{API}/auditoriums/{room.id}").status_code == 404
    assert client.get(f"{API}/cinemas/{cinema.id}").status_code == 404
    assert client.get(f"{API}/cinemas").json() == []
