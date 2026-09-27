"""Đăng ký, đăng nhập, làm mới token, đăng xuất, quên/đặt lại mật khẩu (PRD F1.1–F1.4)."""

from __future__ import annotations

import re

from app.modules.auth import service as auth_service
from tests.integration.factories import PASSWORD


API = "/api/v1"


def _error_code(res) -> str:
    return res.json()["error"]["code"]


def test_register_login_me(client):
    res = client.post(
        f"{API}/auth/register",
        json={"email": "An@Example.com", "password": "Secret123", "full_name": "Nguyễn Văn An"},
    )
    assert res.status_code == 201, res.text
    assert res.json()["email"] == "an@example.com"
    assert res.json()["role"] == "customer"

    tokens = client.post(
        f"{API}/auth/login", json={"email": "an@example.com", "password": "Secret123"}
    ).json()
    me = client.get(
        f"{API}/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["full_name"] == "Nguyễn Văn An"
    assert "password_hash" not in me.json()
    assert "token_version" not in me.json()


def test_register_rejects_duplicate_email_and_weak_password(client, make_user):
    make_user(email="dup@test.vn")
    res = client.post(
        f"{API}/auth/register",
        json={"email": "DUP@test.vn", "password": "Secret123", "full_name": "Dup"},
    )
    assert res.status_code == 409
    assert res.json()["error"] == {
        "code": "DUPLICATE_RESOURCE",
        "message": "Email đã được sử dụng.",
        "details": {"field": "email"},
    }

    res = client.post(
        f"{API}/auth/register",
        json={"email": "x@test.vn", "password": "onlyletters", "full_name": "Xx"},
    )
    assert res.status_code == 422
    assert _error_code(res) == "VALIDATION_ERROR"


def test_validation_error_never_echoes_the_submitted_password(client):
    res = client.post(
        f"{API}/auth/register",
        json={"email": "x@test.vn", "password": "short1", "full_name": "Xx"},
    )
    assert res.status_code == 422
    assert "short1" not in res.text
    detail = res.json()["error"]["details"][0]
    assert detail["location"] == ["body", "password"]
    assert "input" not in detail


def test_login_wrong_password_and_locked_account(client, make_user):
    user = make_user()
    res = client.post(f"{API}/auth/login", json={"email": user.email, "password": "wrong-pass1"})
    assert res.status_code == 401
    assert _error_code(res) == "UNAUTHENTICATED"

    res = client.post(f"{API}/auth/login", json={"email": "nobody@test.vn", "password": PASSWORD})
    assert res.status_code == 401

    locked = make_user(is_active=False)
    res = client.post(f"{API}/auth/login", json={"email": locked.email, "password": PASSWORD})
    assert res.status_code == 403
    assert _error_code(res) == "ACCOUNT_LOCKED"


def test_protected_route_requires_valid_access_token(client, make_user):
    res = client.get(f"{API}/users/me")
    assert res.status_code == 401
    assert _error_code(res) == "UNAUTHENTICATED"
    garbage = client.get(f"{API}/users/me", headers={"Authorization": "Bearer garbage"})
    assert garbage.status_code == 401

    user = make_user()
    tokens = client.post(
        f"{API}/auth/login", json={"email": user.email, "password": PASSWORD}
    ).json()
    # Refresh token không được dùng thay access token.
    res = client.get(
        f"{API}/users/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"}
    )
    assert res.status_code == 401


def test_refresh_then_logout_revokes_all_tokens(client, make_user):
    user = make_user()
    tokens = client.post(
        f"{API}/auth/login", json={"email": user.email, "password": PASSWORD}
    ).json()

    new = client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert new.status_code == 200
    headers = {"Authorization": f"Bearer {new.json()['access_token']}"}

    assert client.post(f"{API}/auth/logout", headers=headers).status_code == 204
    res = client.get(f"{API}/users/me", headers=headers)
    assert res.status_code == 401
    assert _error_code(res) == "TOKEN_EXPIRED"
    res = client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert res.status_code == 401


def test_forgot_and_reset_password_link_works_once(client, make_user, monkeypatch):
    sent = []
    monkeypatch.setattr(
        auth_service, "send_email", lambda to, subject, body: sent.append((to, body))
    )
    user = make_user()

    unknown = client.post(f"{API}/auth/forgot-password", json={"email": "unknown@test.vn"})
    assert unknown.status_code == 202
    assert sent == []  # cùng một phản hồi, nhưng không gửi gì cho email không tồn tại

    assert client.post(f"{API}/auth/forgot-password", json={"email": user.email}).status_code == 202
    assert len(sent) == 1 and sent[0][0] == user.email
    match = re.search(r"token=(\S+)", sent[0][1])
    assert match is not None
    token = match.group(1)

    res = client.post(
        f"{API}/auth/reset-password", json={"token": token, "new_password": "NewPass123"}
    )
    assert res.status_code == 204
    res = client.post(
        f"{API}/auth/reset-password", json={"token": token, "new_password": "Other1234"}
    )
    assert res.status_code == 422
    assert _error_code(res) == "RESET_TOKEN_INVALID"

    new_login = {"email": user.email, "password": "NewPass123"}
    assert client.post(f"{API}/auth/login", json=new_login).status_code == 200
    old_login = {"email": user.email, "password": PASSWORD}
    assert client.post(f"{API}/auth/login", json=old_login).status_code == 401


def test_change_password_requires_current_password(client, make_user, login):
    user = make_user()
    headers = login(user)
    body = {"current_password": "wrong", "new_password": "NewPass123"}
    res = client.post(f"{API}/users/me/change-password", json=body, headers=headers)
    assert res.status_code == 400
    assert _error_code(res) == "WRONG_PASSWORD"

    body["current_password"] = PASSWORD
    res = client.post(f"{API}/users/me/change-password", json=body, headers=headers)
    assert res.status_code == 204
    # Đổi mật khẩu thì mọi phiên đều bị đăng xuất.
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401


def test_json_responses_declare_utf8_charset(client, make_user, login):
    # Thiếu charset, Windows PowerShell 5.1 đọc response theo Latin-1 và làm hỏng tiếng Việt.
    res = client.get(f"{API}/users/me", headers=login(make_user()))
    assert res.headers["content-type"] == "application/json; charset=utf-8"
    error = client.get(f"{API}/users/me")
    assert error.headers["content-type"] == "application/json; charset=utf-8"
