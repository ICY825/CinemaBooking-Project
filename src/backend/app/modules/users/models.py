"""Bảng `users`. Chủ sở hữu: module users (ARCHITECTURE mục 5.3)."""

from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.enums import UserRole, db_enum
from app.common.mixins import RowVersionMixin, TimestampMixin
from app.core.database import Base


class User(Base, TimestampMixin, RowVersionMixin):
    """Tài khoản đăng nhập của cả ba vai trò.

    `token_version` tăng khi đăng xuất, đổi/đặt lại mật khẩu, khoá tài khoản hoặc đổi vai trò;
    JWT mang giá trị lúc phát hành nên token cũ bị từ chối ngay (PRD F1.2).
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(20))
    role: Mapped[UserRole] = mapped_column(db_enum(UserRole), default=UserRole.CUSTOMER, index=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    # Nhân viên thuộc đúng một rạp (bán vé quầy, soát vé). Null với khách hàng và admin.
    cinema_id: Mapped[int | None] = mapped_column(ForeignKey("cinemas.id"))
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    loyalty_points: Mapped[int] = mapped_column(Integer, default=0)
