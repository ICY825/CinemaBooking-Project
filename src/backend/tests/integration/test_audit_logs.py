"""Tra cứu audit log (task 6.4, UC-21): chỉ admin, lọc theo hành động/đối tượng, mới nhất trước."""

from __future__ import annotations

from app.common.enums import UserRole


API = "/api/v1"


def _create_staff(client, headers, cinema_id: int, email: str) -> dict:
    res = client.post(
        f"{API}/users",
        json={
            "email": email,
            "password": "Staff1234",
            "full_name": "Nhân viên",
            "role": "staff",
            "cinema_id": cinema_id,
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_only_admin_can_read_audit_logs(client, make_user, login, cinema):
    assert client.get(f"{API}/audit-logs").status_code == 401
    staff = make_user(UserRole.STAFF, cinema_id=cinema.id)
    res = client.get(f"{API}/audit-logs", headers=login(staff))
    assert res.status_code == 403


def test_audit_logs_are_filtered_and_newest_first(client, make_user, login, cinema):
    admin = make_user(UserRole.ADMIN)
    headers = login(admin)
    first = _create_staff(client, headers, cinema.id, "a@test.vn")
    _create_staff(client, headers, cinema.id, "b@test.vn")
    res = client.patch(
        f"{API}/users/{first['id']}",
        json={"full_name": "Đổi tên", "row_version": first["row_version"]},
        headers=headers,
    )
    assert res.status_code == 200

    res = client.get(f"{API}/audit-logs", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 3
    assert [item["action"] for item in body["items"]] == [
        "user.update",
        "user.create",
        "user.create",
    ]

    res = client.get(
        f"{API}/audit-logs",
        params={"entity_type": "users", "entity_id": str(first["id"])},
        headers=headers,
    )
    items = res.json()["items"]
    assert [item["action"] for item in items] == ["user.update", "user.create"]
    assert items[0]["before"]["full_name"] == "Nhân viên"
    assert items[0]["after"]["full_name"] == "Đổi tên"
    assert items[0]["actor_id"] == admin.id

    res = client.get(
        f"{API}/audit-logs", params={"action": "user.create", "page_size": 1}, headers=headers
    )
    assert res.json()["total"] == 2 and len(res.json()["items"]) == 1
