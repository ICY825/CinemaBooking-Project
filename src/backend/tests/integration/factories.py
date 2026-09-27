"""Tạo dữ liệu test bằng model ORM (ADR-003: ORM chỉ còn cho schema, seed và test factory)."""

from __future__ import annotations

from itertools import count

from sqlalchemy.orm import Session

from app.common.enums import UserRole
from app.core.security import hash_password
from app.models import Cinema, User


PASSWORD = "Passw0rd!"
_PASSWORD_HASH = hash_password(PASSWORD)  # bcrypt chậm: băm một lần cho cả phiên test
_sequence = count(1)


def make_cinema(db: Session, name: str = "CGV Test", **kwargs) -> Cinema:
    cinema = Cinema(name=name, city=kwargs.pop("city", "Hà Nội"), address="1 Test St", **kwargs)
    db.add(cinema)
    db.commit()
    return cinema


def make_user(
    db: Session, role: UserRole = UserRole.CUSTOMER, email: str | None = None, **kwargs
) -> User:
    user = User(
        email=email or f"{role.value}{next(_sequence)}@test.vn",
        password_hash=_PASSWORD_HASH,
        full_name=f"Test {role.value}",
        role=role,
        **kwargs,
    )
    db.add(user)
    db.commit()
    return user
