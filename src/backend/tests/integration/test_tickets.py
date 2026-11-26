"""Vé QR, hoá đơn, email, check-in, hoàn/đổi vé, huỷ suất, bán tại quầy, điểm thành viên
(task 5.2, 5.3, 6.1–6.3)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import pytest

from app.common.enums import SeatType, UserRole
from app.core.constants import LOCAL_TZ
from app.models import Refund, Showtime, Ticket, User
from app.modules.bookings import notifications, tickets
from tests.integration import factories as f


API = "/api/v1"


def _starts(days: int, hour: int) -> datetime:
    day = datetime.now(LOCAL_TZ).date() + timedelta(days=days)
    return datetime.combine(day, time(hour), tzinfo=LOCAL_TZ)


def _seat_ids(client, showtime_id):
    data = client.get(f"{API}/showtimes/{showtime_id}/seats").json()
    return {
        f"{r['row_label']}{s['col_number']}": s["seat_id"] for r in data["rows"] for s in r["seats"]
    }


@pytest.fixture
def room(db, cinema):
    room = f.make_auditorium(db, cinema, rows="AB", cols=3)
    for seat in room.seats:
        if seat.row_label == "B":
            seat.seat_type = SeatType.VIP
    db.commit()
    return room


@pytest.fixture
def movie(db):
    return f.make_movie(db, "Phim vé", duration_minutes=100)


def _create_show(client, admin_headers, movie, room, starts):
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
    return {"id": res.json()["id"], "seats": _seat_ids(client, res.json()["id"])}


@pytest.fixture
def show(client, admin_headers, movie, room):
    return _create_show(client, admin_headers, movie, room, _starts(3, 10))


@pytest.fixture
def customer_user(make_user):
    return make_user(UserRole.CUSTOMER)


@pytest.fixture
def customer(login, customer_user):
    return login(customer_user)


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(notifications, "send_email", lambda *args: sent.append(args))
    return sent


def _buy(client, headers, show, *labels, **extra):
    body = {"showtime_id": show["id"], "seat_ids": [show["seats"][x] for x in labels], **extra}
    reservation = client.post(f"{API}/reservations", json=body, headers=headers).json()
    payment = client.post(
        f"{API}/reservations/{reservation['id']}/checkout", json={}, headers=headers
    ).json()
    if payment["payment_url"] is not None:
        res = client.post(f"{API}/payments/mock/{payment['payment']['id']}/simulate")
        assert res.json()["result"] == "confirmed", res.text
    return client.get(f"{API}/reservations/{reservation['id']}", headers=headers).json()


def _move_showtime(db, showtime_id, starts_at):
    showtime = db.get(Showtime, showtime_id)
    showtime.starts_at = starts_at
    showtime.ends_at = starts_at + timedelta(minutes=100)
    db.commit()


# ---- vé, hoá đơn, email, điểm ----------------------------------------------------------


def test_confirmed_order_has_signed_tickets_invoice_email_and_points(
    client, db, admin_headers, customer, customer_user, show, mails
):
    client.post(
        f"{API}/vouchers",
        json={"code": "GIAM10", "discount_type": "percent", "discount_value": 10},
        headers=admin_headers,
    )
    order = _buy(client, customer, show, "A1", "B1", voucher_code="GIAM10")
    assert order["status"] == "confirmed" and order["total"] == 135000
    qrs = [t["qr"] for t in order["tickets"]]
    assert all(q.startswith("CB1.") for q in qrs)
    assert [tickets.parse_qr(q) for q in qrs] == [t["code"] for t in order["tickets"]]
    forged = qrs[0][:-4] + "abcd"
    assert tickets.parse_qr(forged) is None

    # Giảm 10% phân bổ vào tiền vé: 75.000 -> 67.500.
    assert [t.paid_amount for t in db.query(Ticket).order_by(Ticket.id)] == [Decimal(67500)] * 2

    invoice = client.get(f"{API}/reservations/{order['id']}/invoice", headers=customer).json()
    assert invoice["number"].startswith("HD") and invoice["number"].endswith(f"{order['id']:06d}")
    assert (invoice["subtotal"], invoice["discount"], invoice["total"], invoice["vat"]) == (
        150000,
        15000,
        135000,
        12272,
    )
    # Vé gộp theo loại ghế; ghế VIP không có phụ thu trong test này nên cùng giá.
    assert [(ln["description"], ln["quantity"], ln["amount"]) for ln in invoice["lines"]] == [
        ("Vé ghế Thường", 1, 75000),
        ("Vé ghế VIP", 1, 75000),
    ]

    for path, mime in (("tickets.pdf", "application/pdf"), ("invoice.pdf", "application/pdf")):
        res = client.get(f"{API}/reservations/{order['id']}/{path}", headers=customer)
        assert res.status_code == 200 and res.headers["content-type"] == mime
        assert res.content.startswith(b"%PDF")
    png = client.get(f"{API}/tickets/{order['tickets'][0]['id']}/qr.png", headers=customer)
    assert png.headers["content-type"] == "image/png" and png.content.startswith(b"\x89PNG")

    assert len(mails) == 1
    to, subject, body, attachments = mails[0]
    assert to == customer_user.email and order["code"] in subject and "A1" in body
    assert [name.endswith(".pdf") for name, _, _ in attachments] == [True, True]

    db.expire_all()
    assert db.get(User, customer_user.id).loyalty_points == 13  # 135.000 / 10.000


def test_pending_order_has_no_tickets_or_invoice(client, customer, show, make_user, login):
    body = {"showtime_id": show["id"], "seat_ids": [show["seats"]["A1"]]}
    pending = client.post(f"{API}/reservations", json=body, headers=customer).json()
    assert (
        client.get(f"{API}/reservations/{pending['id']}/tickets.pdf", headers=customer).status_code
        == 409
    )
    assert (
        client.get(f"{API}/reservations/{pending['id']}/invoice", headers=customer).status_code
        == 409
    )
    other = login(make_user(UserRole.CUSTOMER))
    assert (
        client.get(f"{API}/reservations/{pending['id']}/invoice", headers=other).status_code == 404
    )


# ---- check-in --------------------------------------------------------------------------


def test_check_in_rules(client, db, make_user, login, customer, show, cinema):
    order = _buy(client, customer, show, "A1")
    qr = order["tickets"][0]["qr"]
    staff = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    other_staff = login(make_user(UserRole.STAFF, cinema_id=f.make_cinema(db, "Rạp khác").id))

    res = client.post(f"{API}/checkin", json={"qr": qr}, headers=staff)
    assert res.status_code == 409 and res.json()["error"]["code"] == "CHECKIN_WINDOW"  # còn 3 ngày

    _move_showtime(db, show["id"], datetime.now(UTC) + timedelta(minutes=10))
    assert client.post(f"{API}/checkin", json={"qr": qr}, headers=customer).status_code == 403
    res = client.post(f"{API}/checkin", json={"qr": qr}, headers=other_staff)
    assert res.status_code == 403 and res.json()["error"]["code"] == "WRONG_CINEMA"
    res = client.post(f"{API}/checkin", json={"qr": qr[:-4] + "0000"}, headers=staff)
    assert res.status_code == 422 and res.json()["error"]["code"] == "TICKET_INVALID"

    res = client.post(f"{API}/checkin", json={"qr": qr}, headers=staff)
    assert res.status_code == 200, res.text
    assert (res.json()["status"], res.json()["seat_label"], res.json()["movie_title"]) == (
        "used",
        "A1",
        "Phim vé",
    )
    again = client.post(f"{API}/checkin", json={"qr": qr}, headers=staff)
    assert again.status_code == 409 and again.json()["error"]["code"] == "TICKET_ALREADY_USED"
    assert again.json()["error"]["details"]["checked_in_at"]

    # Vé đã soát không huỷ/đổi được nữa.
    ticket_id = order["tickets"][0]["id"]
    assert client.post(f"{API}/tickets/{ticket_id}/cancel", headers=customer).status_code == 409


def test_check_in_window_closes_after_start(client, db, make_user, login, customer, show, cinema):
    order = _buy(client, customer, show, "A2")
    _move_showtime(db, show["id"], datetime.now(UTC) - timedelta(minutes=20))
    staff = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    res = client.post(f"{API}/checkin", json={"qr": order["tickets"][0]["qr"]}, headers=staff)
    assert res.status_code == 409 and res.json()["error"]["code"] == "CHECKIN_WINDOW"


# ---- hoàn vé ---------------------------------------------------------------------------


def test_refund_policy_full_partial_none(client, db, customer, customer_user, show):
    order = _buy(client, customer, show, "A1", "A2", "A3")
    t1, t2, t3 = (t["id"] for t in order["tickets"])

    quote = client.get(f"{API}/tickets/{t1}/refund-quote", headers=customer).json()
    assert (quote["refund_percent"], quote["refund_amount"], quote["exchangeable"]) == (
        100,
        75000,
        True,
    )
    res = client.post(f"{API}/tickets/{t1}/cancel", headers=customer)
    assert res.status_code == 200, res.text
    assert (
        res.json()["ticket_status"],
        res.json()["refund_amount"],
        res.json()["reservation_status"],
    ) == ("refunded", 75000, "confirmed")
    seats = client.get(f"{API}/showtimes/{show['id']}/seats").json()["rows"][0]["seats"]
    assert seats[0]["status"] == "available"  # ghế được bán lại

    _move_showtime(db, show["id"], datetime.now(UTC) + timedelta(hours=5))
    res = client.post(f"{API}/tickets/{t2}/cancel", headers=customer)
    assert (res.json()["refund_percent"], res.json()["refund_amount"]) == (70, 52500)

    _move_showtime(db, show["id"], datetime.now(UTC) + timedelta(hours=1))
    res = client.post(f"{API}/tickets/{t3}/cancel", headers=customer)
    assert res.status_code == 409 and res.json()["error"]["code"] == "REFUND_NOT_ALLOWED"

    assert sum(r.amount for r in db.query(Refund)) == Decimal(127500)
    db.expire_all()
    assert (
        db.get(User, customer_user.id).loyalty_points == 22 - 7 - 5
    )  # cộng 22, trừ theo tiền hoàn


def test_cancelling_all_tickets_closes_order(client, customer, show):
    order = _buy(client, customer, show, "B2")
    res = client.post(f"{API}/tickets/{order['tickets'][0]['id']}/cancel", headers=customer)
    assert res.json()["reservation_status"] == "refunded"


# ---- đổi vé ----------------------------------------------------------------------------


def test_exchange_same_price_then_no_second_exchange(
    client, db, admin_headers, customer, movie, room, show
):
    later = _create_show(client, admin_headers, movie, room, _starts(3, 15))
    order = _buy(client, customer, show, "A1")
    old_ticket = order["tickets"][0]

    res = client.post(
        f"{API}/tickets/{old_ticket['id']}/exchange",
        json={"showtime_id": later["id"], "seat_id": later["seats"]["A2"]},
        headers=customer,
    )
    assert res.status_code == 200, res.text
    new_order = res.json()
    assert (new_order["status"], new_order["total"]) == ("confirmed", 0)
    new_ticket = new_order["tickets"][0]
    assert new_ticket["exchanged_from_id"] == old_ticket["id"]
    assert db.get(Ticket, new_ticket["id"]).paid_amount == Decimal(75000)
    db.expire_all()
    assert db.get(Ticket, old_ticket["id"]).status == "cancelled"
    old_seats = client.get(f"{API}/showtimes/{show['id']}/seats").json()["rows"][0]["seats"]
    assert old_seats[0]["status"] == "available"

    res = client.post(
        f"{API}/tickets/{new_ticket['id']}/exchange",
        json={"showtime_id": show["id"], "seat_id": show["seats"]["A3"]},
        headers=customer,
    )
    assert res.status_code == 409 and res.json()["error"]["code"] == "EXCHANGE_NOT_ALLOWED"


def test_exchange_to_pricier_seat_requires_paying_difference(
    client, db, admin_headers, customer, movie, room, show
):
    client.post(
        f"{API}/price-rules",
        json={"name": "VIP", "seat_type": "vip", "surcharge": 20000},
        headers=admin_headers,
    )
    later = _create_show(client, admin_headers, movie, room, _starts(3, 15))
    old_ticket = _buy(client, customer, show, "A1")["tickets"][0]

    res = client.post(
        f"{API}/tickets/{old_ticket['id']}/exchange",
        json={"showtime_id": later["id"], "seat_id": later["seats"]["B1"]},
        headers=customer,
    )
    diff_order = res.json()
    assert (
        diff_order["status"],
        diff_order["subtotal"],
        diff_order["discount"],
        diff_order["total"],
    ) == ("pending", 95000, 75000, 20000)
    db.expire_all()
    assert db.get(Ticket, old_ticket["id"]).status == "valid"  # chưa trả chênh lệch thì vé cũ còn

    payment = client.post(
        f"{API}/reservations/{diff_order['id']}/checkout", json={}, headers=customer
    ).json()
    client.post(f"{API}/payments/mock/{payment['payment']['id']}/simulate")
    done = client.get(f"{API}/reservations/{diff_order['id']}", headers=customer).json()
    assert (
        done["status"] == "confirmed"
        and done["tickets"][0]["exchanged_from_id"] == old_ticket["id"]
    )
    db.expire_all()
    assert db.get(Ticket, old_ticket["id"]).status == "cancelled"
    assert db.get(Ticket, done["tickets"][0]["id"]).paid_amount == Decimal(95000)


def test_exchange_rules(client, db, admin_headers, customer, room, show):
    other_movie = f.make_movie(db, "Phim khác", duration_minutes=90)
    other_show = _create_show(client, admin_headers, other_movie, room, _starts(4, 10))
    ticket = _buy(client, customer, show, "A1")["tickets"][0]
    res = client.post(
        f"{API}/tickets/{ticket['id']}/exchange",
        json={"showtime_id": other_show["id"], "seat_id": other_show["seats"]["A1"]},
        headers=customer,
    )
    assert res.status_code == 409 and res.json()["error"]["code"] == "EXCHANGE_NOT_ALLOWED"


# ---- huỷ suất (F4.5) -------------------------------------------------------------------


def test_cancelling_showtime_refunds_paid_and_cancels_pending(
    client, db, admin_headers, make_user, login, customer, show
):
    combo = client.post(
        f"{API}/combos", json={"name": "Bắp", "price": 50000}, headers=admin_headers
    ).json()
    paid = _buy(client, customer, show, "A1", combos=[{"combo_id": combo["id"], "quantity": 1}])
    other = login(make_user(UserRole.CUSTOMER))
    pending = client.post(
        f"{API}/reservations",
        json={"showtime_id": show["id"], "seat_ids": [show["seats"]["B1"]]},
        headers=other,
    ).json()

    res = client.post(
        f"{API}/showtimes/{show['id']}/cancel", json={"row_version": 1}, headers=admin_headers
    )
    assert res.status_code == 200, res.text
    assert (
        client.get(f"{API}/reservations/{paid['id']}", headers=customer).json()["status"]
        == "refunded"
    )
    assert (
        client.get(f"{API}/reservations/{pending['id']}", headers=other).json()["status"]
        == "cancelled"
    )
    refunds = db.query(Refund).filter_by(reservation_id=paid["id"]).all()
    assert [(r.reason, r.amount) for r in refunds] == [
        ("showtime_cancel", Decimal(125000))
    ]  # vé + combo
    db.expire_all()
    assert db.query(Ticket).filter_by(reservation_id=paid["id"]).one().status == "refunded"


# ---- bán tại quầy ----------------------------------------------------------------------


def test_pos_sale_by_staff(client, db, make_user, login, customer_user, show, cinema, mails):
    staff = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    body = {
        "showtime_id": show["id"],
        "seat_ids": [show["seats"]["A1"], show["seats"]["A2"]],
        "customer_email": customer_user.email,
    }
    res = client.post(f"{API}/pos/sales", json=body, headers=staff)
    assert res.status_code == 201, res.text
    sale = res.json()
    assert (sale["status"], sale["channel"], len(sale["tickets"])) == ("confirmed", "counter", 2)
    payments = client.get(f"{API}/reservations/{sale['id']}/payments", headers=staff).json()
    assert [(p["provider"], p["status"]) for p in payments] == [("cash", "succeeded")]
    db.expire_all()
    assert db.get(User, customer_user.id).loyalty_points == 15
    assert len(mails) == 1

    walk_in = client.post(
        f"{API}/pos/sales",
        json={"showtime_id": show["id"], "seat_ids": [show["seats"]["A3"]]},
        headers=staff,
    )
    assert walk_in.status_code == 201 and walk_in.json()["tickets"]
    assert len(mails) == 1  # khách lẻ không có email

    other_staff = login(make_user(UserRole.STAFF, cinema_id=f.make_cinema(db, "Rạp xa").id))
    res = client.post(
        f"{API}/pos/sales",
        json={"showtime_id": show["id"], "seat_ids": [show["seats"]["B1"]]},
        headers=other_staff,
    )
    assert res.status_code == 403 and res.json()["error"]["code"] == "WRONG_CINEMA"
    assert (
        client.post(
            f"{API}/pos/sales",
            json={**body, "seat_ids": [show["seats"]["B2"]], "customer_email": "khong@co.vn"},
            headers=staff,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/pos/sales",
            json={"showtime_id": show["id"], "seat_ids": [show["seats"]["B3"]]},
            headers=login(customer_user),
        ).status_code
        == 403
    )
