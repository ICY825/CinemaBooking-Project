"""Fixture cho integration test: tạo người dùng, rạp và đăng nhập qua API thật."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.common.enums import UserRole
from app.models import Cinema, User
from tests.integration import factories as f


@pytest.fixture
def make_user(db: Session) -> Callable[..., User]:
    def _make(role: UserRole = UserRole.CUSTOMER, email: str | None = None, **kwargs) -> User:
        return f.make_user(db, role, email, **kwargs)

    return _make


@pytest.fixture
def cinema(db: Session) -> Cinema:
    return f.make_cinema(db)


@pytest.fixture
def login(client: TestClient) -> Callable[[User], dict[str, str]]:
    def _login(user: User) -> dict[str, str]:
        res = client.post("/api/v1/auth/login", json={"email": user.email, "password": f.PASSWORD})
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    return _login


@pytest.fixture
def admin_headers(make_user, login) -> dict[str, str]:
    return login(make_user(UserRole.ADMIN))
