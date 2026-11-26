"""Truy vấn bảng `users`. Chủ sở hữu: module users. SQL tay + dataclass (ADR-003).

Mọi SQL trên `users`, kể cả từ luồng đăng ký/đăng nhập của module `auth`, đi qua đây theo quy
tắc "mỗi bảng có đúng một repository sở hữu" (ARCHITECTURE mục 5.3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.utils import expect
from app.common.utils.pagination import LIKE_ESCAPE, PageParams, contains_pattern


@dataclass(frozen=True)
class UserRow:
    """Có `password_hash` vì luồng đăng nhập cần; schema response không bao giờ lấy trường này."""

    id: int
    email: str
    password_hash: str
    full_name: str
    phone: str | None
    role: str
    is_active: bool
    cinema_id: int | None
    token_version: int
    loyalty_points: int
    row_version: int
    created_at: datetime
    updated_at: datetime


_COLUMNS = """
    id, email, password_hash, full_name, phone, role, is_active, cinema_id, token_version,
    loyalty_points, row_version, created_at, updated_at
"""
_UPDATABLE_COLUMNS = ("full_name", "phone", "role", "is_active", "cinema_id", "token_version")


def get_by_id(db: Session, user_id: int) -> UserRow | None:
    return sql.query_one(db, UserRow, f"SELECT {_COLUMNS} FROM users WHERE id = :id", id=user_id)


def get_by_email(db: Session, email: str) -> UserRow | None:
    return sql.query_one(
        db, UserRow, f"SELECT {_COLUMNS} FROM users WHERE email = :email", email=email
    )


def email_exists(db: Session, email: str) -> bool:
    return sql.scalar(db, "SELECT 1 FROM users WHERE email = :email", email=email) is not None


def create(
    db: Session,
    *,
    email: str,
    password_hash: str,
    full_name: str,
    phone: str | None,
    role: str,
    cinema_id: int | None = None,
) -> UserRow:
    user_id = sql.insert(
        db,
        """
        INSERT INTO users
            (email, password_hash, full_name, phone, role, cinema_id,
             is_active, token_version, loyalty_points, row_version)
        VALUES
            (:email, :password_hash, :full_name, :phone, :role, :cinema_id, :is_active, 0, 0, 1)
        """,
        email=email,
        password_hash=password_hash,
        full_name=full_name,
        phone=phone,
        role=role,
        cinema_id=cinema_id,
        is_active=True,
    )
    return expect(get_by_id(db, user_id), "Không đọc lại được tài khoản vừa tạo")


def list_page(
    db: Session, page_params: PageParams, *, q: str | None = None, role: str | None = None
) -> tuple[list[UserRow], int]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if q:
        clauses.append(
            f"(lower(email) LIKE :q {LIKE_ESCAPE} OR lower(full_name) LIKE :q {LIKE_ESCAPE})"
        )
        params["q"] = contains_pattern(q)
    if role:
        clauses.append("role = :role")
        params["role"] = role
    where = sql.where(clauses)

    total = sql.scalar(db, f"SELECT COUNT(*) FROM users {where}", **params)
    items = sql.query(
        db,
        UserRow,
        f"""
        SELECT {_COLUMNS} FROM users {where}
        ORDER BY id ASC
        LIMIT :limit OFFSET :offset
        """,
        **params,
        limit=page_params.page_size,
        offset=page_params.offset,
    )
    return items, int(total or 0)


def update_fields(
    db: Session,
    user_id: int,
    expected_row_version: int,
    *,
    revoke_tokens: bool = False,
    **fields: Any,
) -> bool:
    """`revoke_tokens` tăng `token_version`, thu hồi mọi JWT đang có của tài khoản."""
    return sql.update_versioned(
        db,
        table="users",
        record_id=user_id,
        expected_row_version=expected_row_version,
        fields=fields,
        allowed_columns=_UPDATABLE_COLUMNS,
        increments=("token_version",) if revoke_tokens else (),
    )


def revoke_tokens(db: Session, user_id: int) -> None:
    sql.execute(
        db,
        """
        UPDATE users SET token_version = token_version + 1, updated_at = CURRENT_TIMESTAMP
        WHERE id = :id
        """,
        id=user_id,
    )


def set_password_and_revoke(db: Session, user_id: int, password_hash: str) -> None:
    sql.execute(
        db,
        """
        UPDATE users
        SET password_hash = :password_hash,
            token_version = token_version + 1,
            row_version = row_version + 1,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :id
        """,
        id=user_id,
        password_hash=password_hash,
    )


def add_loyalty_points(db: Session, user_id: int, points: int) -> None:
    """Cộng (hoặc trừ khi `points` âm) điểm thành viên, không để âm."""
    sql.execute(
        db,
        """
        UPDATE users
        SET loyalty_points = CASE WHEN loyalty_points + :points < 0 THEN 0
                                  ELSE loyalty_points + :points END,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = :id
        """,
        id=user_id,
        points=points,
    )
