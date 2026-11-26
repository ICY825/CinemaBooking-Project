"""Báo cáo doanh thu, lấp đầy, đối soát (PRD F8, task 7.1, 7.3, 5.4)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

import pytest

from app.common.enums import UserRole
from app.core.constants import LOCAL_TZ
from app.models import Payment
from tests.integration import factories as f


API = "/api/v1"


def _show(client, admin_headers, movie, room, days, hour):
    starts = datetime.combine(
        datetime.now(LOCAL_TZ).date() + timedelta(days=days), time(hour), tzinfo=LOCAL_TZ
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
    return {
        "id": res.json()["id"],
        "seats": {
            f"{r['row_label']}{s['col_number']}": s["seat_id"]
            for r in data["rows"]
            for s in r["seats"]
        },
    }


def _buy(client, headers, show, *labels):
    body = {"showtime_id": show["id"], "seat_ids": [show["seats"][x] for x in labels]}
    reservation = client.post(f"{API}/reservations", json=body, headers=headers).json()
    payment = client.post(
        f"{API}/reservations/{reservation['id']}/checkout", json={}, headers=headers
    ).json()
    client.post(f"{API}/payments/mock/{payment['payment']['id']}/simulate")
    return client.get(f"{API}/reservations/{reservation['id']}", headers=headers).json()


@pytest.fixture
def sales(client, db, admin_headers, make_user, login, cinema):
    """Phim A: khách mua A1, A2 online (150k), quầy bán A3 tiền mặt (75k), khách huỷ A1 (hoàn
    75k). Phim B: khách mua 1 vé (75k)."""
    room = f.make_auditorium(db, cinema, rows="AB", cols=3)
    movie_a = f.make_movie(db, "Phim A", duration_minutes=100)
    movie_b = f.make_movie(db, "Phim B", duration_minutes=100)
    show_a = _show(client, admin_headers, movie_a, room, 3, 10)
    show_b = _show(client, admin_headers, movie_b, room, 3, 15)
    customer = login(make_user(UserRole.CUSTOMER))
    order = _buy(client, customer, show_a, "A1", "A2")
    staff = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    res = client.post(
        f"{API}/pos/sales",
        json={"showtime_id": show_a["id"], "seat_ids": [show_a["seats"]["A3"]]},
        headers=staff,
    )
    assert res.status_code == 201, res.text
    assert (
        client.post(
            f"{API}/tickets/{order['tickets'][0]['id']}/cancel", headers=customer
        ).status_code
        == 200
    )
    _buy(client, customer, show_b, "B1")
    return {
        "movie_a": movie_a,
        "movie_b": movie_b,
        "show_a": show_a,
        "show_b": show_b,
        "staff": staff,
    }


def test_revenue_by_movie_is_paid_minus_refunded(client, admin_headers, sales):
    report = client.get(
        f"{API}/reports/revenue", params={"group_by": "movie"}, headers=admin_headers
    ).json()
    rows = {r["label"]: r for r in report["rows"]}
    assert (rows["Phim A"]["gross"], rows["Phim A"]["refunded"], rows["Phim A"]["net"]) == (
        225000,
        75000,
        150000,
    )
    assert (rows["Phim A"]["orders"], rows["Phim A"]["tickets_sold"]) == (2, 2)
    assert (rows["Phim B"]["net"], rows["Phim B"]["tickets_sold"]) == (75000, 1)
    assert [r["label"] for r in report["rows"]] == ["Phim A", "Phim B"]  # doanh thu giảm dần
    assert (report["totals"]["gross"], report["totals"]["refunded"], report["totals"]["net"]) == (
        300000,
        75000,
        225000,
    )


def test_revenue_other_groupings_and_exports(client, admin_headers, sales, cinema):
    by_cinema = client.get(
        f"{API}/reports/revenue", params={"group_by": "cinema"}, headers=admin_headers
    ).json()
    assert [(r["label"], r["net"]) for r in by_cinema["rows"]] == [(cinema.name, 225000)]
    by_day = client.get(
        f"{API}/reports/revenue", params={"group_by": "day"}, headers=admin_headers
    ).json()
    assert [r["key"] for r in by_day["rows"]] == [datetime.now(LOCAL_TZ).date().isoformat()]
    by_show = client.get(
        f"{API}/reports/revenue", params={"group_by": "showtime"}, headers=admin_headers
    ).json()
    assert len(by_show["rows"]) == 2 and "Phim A" in by_show["rows"][0]["label"]

    empty = client.get(
        f"{API}/reports/revenue", params={"cinema_id": 99999}, headers=admin_headers
    ).json()
    assert empty["rows"] == [] and empty["totals"]["net"] == 0

    csv = client.get(
        f"{API}/reports/revenue.csv", params={"group_by": "movie"}, headers=admin_headers
    )
    assert csv.headers["content-type"].startswith("text/csv")
    text = csv.content.decode("utf-8")
    assert text.startswith("﻿key,nhom,so_don") and "Phim A" in text
    pdf = client.get(f"{API}/reports/revenue.pdf", headers=admin_headers)
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")


def test_occupancy(client, admin_headers, sales):
    today = datetime.now(LOCAL_TZ).date()
    params = {"date_from": str(today), "date_to": str(today + timedelta(days=3))}
    report = client.get(f"{API}/reports/occupancy", params=params, headers=admin_headers).json()
    rows = {r["movie_title"]: r for r in report["showtimes"]}
    # A: A1 đã hoàn nên chỉ còn A2, A3 bán.
    assert (
        rows["Phim A"]["sold_seats"],
        rows["Phim A"]["total_seats"],
        rows["Phim A"]["occupancy_percent"],
    ) == (2, 6, 33.3)
    assert rows["Phim B"]["sold_seats"] == 1
    assert (report["sold_seats"], report["total_seats"], report["occupancy_percent"]) == (
        3,
        12,
        25.0,
    )
    csv = client.get(f"{API}/reports/occupancy.csv", params=params, headers=admin_headers)
    assert "Phim A" in csv.content.decode("utf-8")


def test_reconciliation_lists_groups_and_anomalies(client, db, admin_headers, sales):
    stale = Payment(
        reservation_id=db.query(Payment).first().reservation_id,
        provider="mock",
        amount=1000,
        status="pending",
        idempotency_key="stale-1",
        created_at=datetime.now(UTC) - timedelta(hours=1),
    )
    db.add(stale)
    db.commit()
    report = client.get(f"{API}/reports/reconciliation", headers=admin_headers).json()
    groups = {(g["provider"], g["status"]): (g["count"], g["amount"]) for g in report["payments"]}
    assert groups[("mock", "succeeded")] == (2, 225000)
    assert groups[("cash", "succeeded")] == (1, 75000)
    assert report["refunds"] == [{"reason": "ticket_cancel", "count": 1, "amount": 75000}]
    assert report["refund_to_gateway"] == 75000  # hoàn cho giao dịch mock, không phải tiền mặt
    kinds = [(a["kind"], a["payment_id"]) for a in report["anomalies"]]
    assert ("stale_pending_payment", stale.id) in kinds


def test_report_permissions_and_validation(client, admin_headers, make_user, login, cinema):
    staff = login(make_user(UserRole.STAFF, cinema_id=cinema.id))
    assert client.get(f"{API}/reports/revenue", headers=staff).status_code == 403
    assert client.get(f"{API}/reports/revenue").status_code == 401
    res = client.get(
        f"{API}/reports/revenue",
        params={"date_from": "2026-12-31", "date_to": "2026-01-01"},
        headers=admin_headers,
    )
    assert res.status_code == 422
    res = client.get(
        f"{API}/reports/revenue",
        params={"date_from": "2020-01-01", "date_to": "2026-01-01"},
        headers=admin_headers,
    )
    assert res.status_code == 422
    assert (
        client.get(
            f"{API}/reports/revenue", params={"group_by": "user"}, headers=admin_headers
        ).status_code
        == 422
    )
