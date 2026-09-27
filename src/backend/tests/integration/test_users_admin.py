"""Quản lý tài khoản cho admin, hồ sơ cá nhân và khoá lạc quan (PRD F1.4–F1.5, BR6)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.common.enums import UserRole
from app.models import AuditLog, Cinema


API = "/api/v1"


def test_customer_and_staff_cannot_manage_accounts(client, make_user, login, cinema):
    for user in (make_user(UserRole.CUSTOMER), make_user(UserRole.STAFF, cinema_id=cinema.id)):
        res = client.get(f"{API}/users", headers=login(user))
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "PERMISSION_DENIED"


def test_admin_creates_staff_with_cinema_scope_and_audit(client, db, make_user, login, cinema):
    admin = make_user(UserRole.ADMIN)
    headers = login(admin)
    body = {
        "email": "staff@test.vn",
        "password": "Staff1234",
        "full_name": "Thu Ngân",
        "role": "staff",
    }

    res = client.post(f"{API}/users", json=body, headers=headers)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "CINEMA_REQUIRED"

    res = client.post(f"{API}/users", json={**body, "cinema_id": cinema.id}, headers=headers)
    assert res.status_code == 201, res.text
    assert res.json()["cinema_id"] == cinema.id

    log = db.query(AuditLog).filter_by(action="user.create").one()
    assert log.actor_id == admin.id
    assert log.after["email"] == "staff@test.vn"
    assert "password_hash" not in log.after
    assert "token_version" not in log.after
    # request_id trong audit khớp header trả về, để lần từ bản ghi audit ra dòng log.
    assert log.request_id == res.headers["x-request-id"]


def test_staff_cannot_be_assigned_to_a_deleted_cinema(client, db, make_user, login):
    admin = make_user(UserRole.ADMIN)
    closed = Cinema(name="Đã đóng", city="HCM", address="x", deleted_at=datetime.now(UTC))
    db.add(closed)
    db.commit()
    res = client.post(
        f"{API}/users",
        json={
            "email": "s@test.vn",
            "password": "Staff1234",
            "full_name": "Nhân viên",
            "role": "staff",
            "cinema_id": closed.id,
        },
        headers=login(admin),
    )
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_admin_list_filters_searches_and_paginates(client, make_user, login):
    admin = make_user(UserRole.ADMIN)
    for _ in range(3):
        make_user(UserRole.CUSTOMER)
    make_user(UserRole.CUSTOMER, email="an_nguyen@test.vn")
    headers = login(admin)

    res = client.get(f"{API}/users", params={"role": "customer", "page_size": 2}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 4 and len(data["items"]) == 2
    assert data["page"] == 1 and data["page_size"] == 2

    # `_` trong từ khoá được so khớp nguyên văn, không phải ký tự đại diện của LIKE.
    res = client.get(f"{API}/users", params={"q": "AN_NGUYEN"}, headers=headers)
    assert [u["email"] for u in res.json()["items"]] == ["an_nguyen@test.vn"]

    res = client.get(f"{API}/users", params={"page_size": 101}, headers=headers)
    assert res.status_code == 422


def test_update_with_stale_row_version_is_rejected(client, make_user, login):
    admin = make_user(UserRole.ADMIN)
    target = make_user(UserRole.CUSTOMER)
    headers = login(admin)
    version = target.row_version

    res = client.patch(
        f"{API}/users/{target.id}",
        json={"full_name": "Tên mới", "row_version": version},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["row_version"] == version + 1

    # Admin thứ hai vẫn giữ phiên bản cũ thì không được ghi đè thay đổi vừa rồi.
    res = client.patch(
        f"{API}/users/{target.id}",
        json={"phone": "0901234567", "row_version": version},
        headers=headers,
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "VERSION_CONFLICT"

    res = client.patch(f"{API}/users/{target.id}", json={"phone": "0901234567"}, headers=headers)
    assert res.status_code == 422  # thiếu row_version


def test_update_unknown_user_returns_404(client, make_user, login):
    admin = make_user(UserRole.ADMIN)
    res = client.patch(f"{API}/users/9999", json={"row_version": 1}, headers=login(admin))
    assert res.status_code == 404
    assert client.get(f"{API}/users/9999", headers=login(admin)).status_code == 404


def test_disabling_user_revokes_their_session_and_is_audited(client, db, make_user, login):
    admin = make_user(UserRole.ADMIN)
    target = make_user(UserRole.CUSTOMER)
    target_headers = login(target)

    res = client.patch(
        f"{API}/users/{target.id}",
        json={"is_active": False, "row_version": target.row_version},
        headers=login(admin),
    )
    assert res.status_code == 200
    assert client.get(f"{API}/users/me", headers=target_headers).status_code == 401

    log = db.query(AuditLog).filter_by(action="user.update").one()
    assert log.before["is_active"] is True
    assert log.after["is_active"] is False


def test_admin_cannot_lock_out_themselves(client, make_user, login):
    admin = make_user(UserRole.ADMIN)
    res = client.patch(
        f"{API}/users/{admin.id}",
        json={"role": "customer", "row_version": admin.row_version},
        headers=login(admin),
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "SELF_LOCKOUT"


def test_profile_update_ignores_null_for_required_fields(client, make_user, login):
    user = make_user()
    res = client.patch(
        f"{API}/users/me",
        json={"full_name": None, "phone": "0912345678", "row_version": user.row_version},
        headers=login(user),
    )
    assert res.status_code == 200
    assert res.json()["full_name"] == "Test customer"
    assert res.json()["phone"] == "0912345678"

    # null tường minh xoá được cột cho phép null.
    res = client.patch(
        f"{API}/users/me",
        json={"phone": None, "row_version": res.json()["row_version"]},
        headers=login(user),
    )
    assert res.json()["phone"] is None
