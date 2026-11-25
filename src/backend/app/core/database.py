"""Engine, session và declarative base dùng chung.

Naming convention được đặt tường minh để tên constraint/index do Alembic sinh ra ổn định
giữa các lần autogenerate. Đổi convention là phải có migration đổi tên constraint tương ứng,
vì migration 0001 đã tạo schema theo đúng các tên này.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import Connection, MetaData, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def engine_options(url: str) -> dict[str, Any]:
    """Tham số `create_engine` theo loại DB. Dùng chung cho app, Alembic và test.

    - MySQL: cột `DATETIME` không lưu múi giờ, còn `CURRENT_TIMESTAMP` tính theo `time_zone`
      của phiên. Ép phiên về UTC để giá trị do server sinh (`created_at`) và giá trị do Python
      ghi (`datetime.now(UTC)`) cùng hệ quy chiếu (SPEC mục 1: DB lưu UTC). `pool_recycle`
      nhỏ hơn `wait_timeout` mặc định (8 giờ) để không dùng phải kết nối đã bị server đóng.
    - SQLite chỉ dùng cho chạy nhanh và test; TestClient gọi từ thread khác thread tạo kết nối.
    """
    if url.startswith("mysql"):
        return {
            "pool_pre_ping": True,
            "pool_recycle": 3600,
            "connect_args": {"charset": "utf8mb4", "init_command": "SET time_zone = '+00:00'"},
        }
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    return {"pool_pre_ping": True}


engine = create_engine(settings.DATABASE_URL, **engine_options(settings.DATABASE_URL))

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def truncate_tables(connection: Connection, table_names: list[str]) -> None:
    """Xoá sạch dữ liệu các bảng và đặt lại id tự tăng; giữ schema. Dùng cho seed `--reset` và
    fixture test, không dùng trong code nghiệp vụ. Tên bảng lấy từ `Base.metadata`."""
    if connection.dialect.name == "mysql":
        # TRUNCATE bị khoá ngoại chặn kể cả khi bảng con rỗng: tắt kiểm tra trong phiên này.
        connection.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        try:
            for name in table_names:
                connection.execute(text(f"TRUNCATE TABLE `{name}`"))
        finally:
            connection.execute(text("SET FOREIGN_KEY_CHECKS = 1"))
        return
    for name in reversed(table_names):  # bảng con trước, bảng cha sau
        connection.execute(text(f"DELETE FROM `{name}`"))  # noqa: S608 - tên bảng từ metadata
