"""Thanh toán: checkout, IPN mock/VNPay, xác nhận đơn, hoàn tiền tự động (PRD F5.4, BR3)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from urllib.parse import parse_qsl, urlsplit

import pytest

from app.common.enums import ShowtimeStatus, UserRole
from app.core.config import settings
from app.core.constants import LOCAL_TZ
from app.integrations.payments import mock, vnpay
from app.models import Reservation, Showtime, ShowtimeSeat, Ticket, Voucher
from tests.integration import factories as f


API = "/api/v1"


@pytest.fixture
def show(client, db, admin_headers, cinema):
    room = f.make_auditorium(db, cinema, rows="AB", cols=3)
    movie = f.make_movie(db, "Phim thanh toán")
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
    seats = {
        f"{r['row_label']}{s['col_number']}": s["seat_id"] for r in data["rows"] for s in r["seats"]
    }
    return {"id": res.json()["id"], "seats": seats}


@pytest.fixture
def customer(make_user, login):
    return login(make_user(UserRole.CUSTOMER))


def _reserve(client, headers, show, *labels, **extra):
    body = {"showtime_id": show["id"], "seat_ids": [show["seats"][x] for x in labels], **extra}
    res = client.post(f"{API}/reservations", json=body, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def _checkout(client, headers, reservation_id, provider="mock", key=None):
    extra = {"Idempotency-Key": key} if key else {}
    return client.post(
        f"{API}/reservations/{reservation_id}/checkout",
        json={"provider": provider},
        headers={**headers, **extra},
    )


def _mock_ipn(client, payment, status="success", txn="TX-1", amount=None, signature=None):
    amount = int(payment["amount"]) if amount is None else amount
    body = {
        "txn_ref": payment["txn_ref"],
        "transaction_id": txn,
        "amount": amount,
        "status": status,
        "signature": signature
        or mock.sign(settings.PAYMENT_MOCK_SECRET, payment["txn_ref"], txn, amount, status),
    }
    return client.post(f"{API}/payments/mock/ipn", json=body)


def _statuses(client, show):
    data = client.get(f"{API}/showtimes/{show['id']}/seats").json()
    return {
        f"{r['row_label']}{s['col_number']}": s["status"] for r in data["rows"] for s in r["seats"]
    }


def test_mock_checkout_success_confirms_and_issues_tickets(client, db, customer, show):
    reservation = _reserve(client, customer, show, "A1", "A2")
    res = _checkout(client, customer, reservation["id"])
    assert res.status_code == 200, res.text
    checkout = res.json()
    payment = checkout["payment"]
    assert (payment["status"], payment["amount"], payment["provider"]) == (
        "pending",
        150000,
        "mock",
    )
    assert checkout["payment_url"].endswith(
        f"/payments/mock/{payment['id']}/simulate?result=success"
    )

    res = _mock_ipn(client, payment)
    assert res.status_code == 200, res.text
    assert res.json()["result"] == "confirmed"
    assert res.json()["payment"]["status"] == "succeeded" and res.json()["payment"]["paid_at"]

    confirmed = client.get(f"{API}/reservations/{reservation['id']}", headers=customer).json()
    assert confirmed["status"] == "confirmed"
    assert [(t["row_label"], t["col_number"], t["price"]) for t in confirmed["tickets"]] == [
        ("A", 1, 75000),
        ("A", 2, 75000),
    ]
    assert len({t["code"] for t in confirmed["tickets"]}) == 2
    assert _statuses(client, show)["A1"] == "sold"

    # IPN gửi lặp: không sinh thêm vé, không đổi gì.
    again = _mock_ipn(client, payment)
    assert again.json()["result"] == "duplicate"
    assert db.query(Ticket).count() == 2
    # Đơn đã thanh toán không huỷ được bằng API huỷ đơn chờ.
    assert (
        client.post(f"{API}/reservations/{reservation['id']}/cancel", headers=customer).status_code
        == 409
    )


def test_ipn_rejects_bad_signature_amount_and_unknown_ref(client, customer, show):
    payment = _checkout(client, customer, _reserve(client, customer, show, "A1")["id"]).json()[
        "payment"
    ]
    res = _mock_ipn(client, payment, signature="0" * 64)
    assert res.status_code == 400 and res.json()["error"]["code"] == "PAYMENT_SIGNATURE_INVALID"
    res = _mock_ipn(client, payment, amount=1)
    assert res.status_code == 400 and res.json()["error"]["code"] == "PAYMENT_AMOUNT_MISMATCH"
    res = _mock_ipn(client, {**payment, "txn_ref": "khong-co"})
    assert res.status_code == 404
    assert (
        client.get(f"{API}/payments/{payment['id']}", headers=customer).json()["status"]
        == "pending"
    )


def test_failed_payment_keeps_hold_and_allows_retry(client, customer, show):
    reservation = _reserve(client, customer, show, "B1")
    first = _checkout(client, customer, reservation["id"]).json()["payment"]
    assert _mock_ipn(client, first, status="failed").json()["result"] == "failed"
    assert (
        client.get(f"{API}/reservations/{reservation['id']}", headers=customer).json()["status"]
        == "pending"
    )
    assert _statuses(client, show)["B1"] == "held"

    second = _checkout(client, customer, reservation["id"]).json()["payment"]
    assert second["id"] != first["id"]
    res = client.post(f"{API}/payments/mock/{second['id']}/simulate", params={"result": "success"})
    assert res.json()["result"] == "confirmed"
    payments = client.get(
        f"{API}/reservations/{reservation['id']}/payments", headers=customer
    ).json()
    assert [p["status"] for p in payments] == ["failed", "succeeded"]


def test_payment_after_hold_expired_is_refunded(client, db, admin_headers, customer, show):
    client.post(
        f"{API}/vouchers",
        json={
            "code": "MOTLAN",
            "discount_type": "amount",
            "discount_value": 5000,
            "usage_limit": 1,
        },
        headers=admin_headers,
    )
    reservation = _reserve(client, customer, show, "A3", voucher_code="MOTLAN")
    payment = _checkout(client, customer, reservation["id"]).json()["payment"]
    past = datetime.now(UTC) - timedelta(seconds=1)
    db.get(Reservation, reservation["id"]).expires_at = past
    for seat in db.query(ShowtimeSeat).filter_by(reservation_id=reservation["id"]):
        seat.held_until = past
    db.commit()

    res = _mock_ipn(client, payment)
    assert res.json()["result"] == "refunded"
    assert res.json()["payment"]["status"] == "refunded"
    after = client.get(f"{API}/reservations/{reservation['id']}", headers=customer).json()
    assert (after["status"], after["tickets"], after["seats"]) == ("refunded", [], [])
    assert _statuses(client, show)["A3"] == "available"
    db.expire_all()
    assert db.query(Voucher).one().used_count == 0  # lượt voucher được trả lại
    assert _mock_ipn(client, payment).json()["result"] == "duplicate"


def test_second_successful_payment_is_refunded(client, customer, show):
    reservation = _reserve(client, customer, show, "A1")
    first = _checkout(client, customer, reservation["id"]).json()["payment"]
    second = _checkout(client, customer, reservation["id"]).json()["payment"]
    assert _mock_ipn(client, first, txn="TX-A").json()["result"] == "confirmed"
    res = _mock_ipn(client, second, txn="TX-B")
    assert res.json()["result"] == "refunded"
    after = client.get(f"{API}/reservations/{reservation['id']}", headers=customer).json()
    assert after["status"] == "confirmed" and len(after["tickets"]) == 1


def test_checkout_rules(client, db, make_user, login, customer, show):
    reservation = _reserve(client, customer, show, "A1")
    other = login(make_user(UserRole.CUSTOMER))
    assert _checkout(client, other, reservation["id"]).status_code == 404
    res = _checkout(client, customer, reservation["id"], provider="vnpay")
    assert res.status_code == 409 and res.json()["error"]["code"] == "PAYMENT_PROVIDER_UNAVAILABLE"
    assert _checkout(client, customer, reservation["id"], provider="cash").status_code == 422

    db.get(Showtime, show["id"]).status = ShowtimeStatus.CANCELLED
    db.commit()
    res = _checkout(client, customer, reservation["id"])
    assert res.status_code == 409 and res.json()["error"]["code"] == "INVALID_STATE"
    db.get(Showtime, show["id"]).status = ShowtimeStatus.SCHEDULED
    db.commit()

    client.post(f"{API}/reservations/{reservation['id']}/cancel", headers=customer)
    assert _checkout(client, customer, reservation["id"]).status_code == 409


def test_idempotency_key(client, customer, show):
    first = _reserve(client, customer, show, "A1")
    second = _reserve(client, customer, show, "A2")
    a = _checkout(client, customer, first["id"], key="k-123").json()
    b = _checkout(client, customer, first["id"], key="k-123").json()
    assert a["payment"]["id"] == b["payment"]["id"] and b["payment_url"]
    res = _checkout(client, customer, second["id"], key="k-123")
    assert res.status_code == 409 and res.json()["error"]["details"] == {"field": "idempotency_key"}


def test_zero_total_confirms_without_gateway(client, admin_headers, customer, show):
    client.post(
        f"{API}/vouchers",
        json={"code": "MIENPHI", "discount_type": "amount", "discount_value": 500000},
        headers=admin_headers,
    )
    reservation = _reserve(client, customer, show, "B2", voucher_code="MIENPHI")
    assert reservation["total"] == 0
    res = _checkout(client, customer, reservation["id"])
    assert res.status_code == 200, res.text
    data = res.json()
    assert (data["payment_url"], data["payment"]["status"]) == (None, "succeeded")
    assert data["reservation"]["status"] == "confirmed" and len(data["reservation"]["tickets"]) == 1


def test_payment_visibility(client, make_user, login, admin_headers, customer, show):
    payment = _checkout(client, customer, _reserve(client, customer, show, "A1")["id"]).json()[
        "payment"
    ]
    assert client.get(f"{API}/payments/{payment['id']}", headers=customer).status_code == 200
    assert client.get(f"{API}/payments/{payment['id']}", headers=admin_headers).status_code == 200
    stranger = login(make_user(UserRole.CUSTOMER))
    assert client.get(f"{API}/payments/{payment['id']}", headers=stranger).status_code == 404
    assert client.get(f"{API}/payments/9999", headers=customer).status_code == 404


@pytest.fixture
def vnpay_config(monkeypatch):
    monkeypatch.setattr(settings, "VNPAY_TMN_CODE", "TESTTMN1")
    monkeypatch.setattr(settings, "VNPAY_HASH_SECRET", "VNPAYTESTSECRET")
    return settings.VNPAY_HASH_SECRET


def test_vnpay_flow(client, customer, show, vnpay_config):
    reservation = _reserve(client, customer, show, "A1", "B1")
    res = _checkout(client, customer, reservation["id"], provider="vnpay")
    assert res.status_code == 200, res.text
    payment = res.json()["payment"]
    params = dict(parse_qsl(urlsplit(res.json()["payment_url"]).query))
    assert params["vnp_TxnRef"] == payment["txn_ref"] and params["vnp_Amount"] == "15000000"
    assert vnpay.verify(vnpay_config, params)

    ipn = {
        "vnp_TmnCode": "TESTTMN1",
        "vnp_TxnRef": payment["txn_ref"],
        "vnp_Amount": "15000000",
        "vnp_ResponseCode": "00",
        "vnp_TransactionStatus": "00",
        "vnp_TransactionNo": "14123456",
        "vnp_PayDate": "20261127100500",
    }
    signed = vnpay.sign_params(vnpay_config, ipn)

    def call(p):
        return client.get(f"{API}/payments/vnpay/ipn", params=p).json()

    assert call({**signed, "vnp_Amount": "1"})["RspCode"] == "97"  # sửa tham số sau khi ký
    assert call(vnpay.sign_params(vnpay_config, {**ipn, "vnp_Amount": "1"}))["RspCode"] == "04"
    assert call(vnpay.sign_params(vnpay_config, {**ipn, "vnp_TxnRef": "x"}))["RspCode"] == "01"
    assert call(signed) == {"RspCode": "00", "Message": "Confirm Success"}
    assert call(signed)["RspCode"] == "02"

    after = client.get(f"{API}/reservations/{reservation['id']}", headers=customer).json()
    assert after["status"] == "confirmed" and len(after["tickets"]) == 2
    returned = client.get(f"{API}/payments/vnpay/return", params=signed)
    assert returned.status_code == 200 and returned.json()["status"] == "succeeded"
    assert (
        client.get(f"{API}/payments/vnpay/return", params={**signed, "vnp_Amount": "2"}).status_code
        == 400
    )


def test_vnpay_ipn_without_config_and_customer_cancel_on_gateway(
    client, customer, show, vnpay_config, monkeypatch
):
    reservation = _reserve(client, customer, show, "A2")
    payment = _checkout(client, customer, reservation["id"], provider="vnpay").json()["payment"]
    cancelled = vnpay.sign_params(
        vnpay_config,
        {
            "vnp_TxnRef": payment["txn_ref"],
            "vnp_Amount": "7500000",
            "vnp_ResponseCode": "24",
            "vnp_TransactionStatus": "02",
        },
    )
    assert client.get(f"{API}/payments/vnpay/ipn", params=cancelled).json()["RspCode"] == "00"
    assert (
        client.get(f"{API}/payments/{payment['id']}", headers=customer).json()["status"] == "failed"
    )

    monkeypatch.setattr(settings, "VNPAY_TMN_CODE", "")
    assert client.get(f"{API}/payments/vnpay/ipn", params=cancelled).json()["RspCode"] == "99"
