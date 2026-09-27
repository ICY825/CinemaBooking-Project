"""Danh mục công khai: rạp (task 2.2 sẽ bổ sung phim, phòng, sơ đồ ghế)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.models import Cinema


API = "/api/v1"


def test_list_cinemas_is_public_and_hides_deleted(client, db, cinema):
    db.add(Cinema(name="Old", city="HCM", address="x", deleted_at=datetime.now(UTC)))
    db.add(Cinema(name="Bến Thành", city="HCM", address="y"))
    db.commit()

    res = client.get(f"{API}/cinemas")
    assert res.status_code == 200
    assert [c["name"] for c in res.json()] == ["Bến Thành", "CGV Test"]

    res = client.get(f"{API}/cinemas", params={"city": "HCM"})
    assert [c["name"] for c in res.json()] == ["Bến Thành"]


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "healthy"}
    res = client.get("/ready")
    assert res.status_code == 200
    assert res.json()["checks"]["database"] == "ok"
