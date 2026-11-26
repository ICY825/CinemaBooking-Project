"""Fixture dùng chung cho unit test và integration test.

Integration test mặc định chạy trên SQLite in-memory (nhanh, không cần Docker), schema tạo bằng
`create_all`. Đặt `TEST_DATABASE_URL` trỏ tới một database MySQL trống để chạy cùng bộ test trên
MySQL thật, schema tạo bằng `alembic upgrade head` (CI làm vậy): SQL tay của micro ORM phải
chạy được trên cả hai.

    TEST_DATABASE_URL=mysql+pymysql://cinema:...@localhost:3306/cinema_booking_test pytest
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path


# Settings được khởi tạo lúc import `app.core.config`, trước khi fixture chạy, nên phải đặt
# biến môi trường ngay ở đây. Gán thẳng (không setdefault) để không đọc nhầm .env của máy dev.
os.environ["JWT_SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["BACKGROUND_JOBS_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import engine_options, get_db, truncate_tables
from app.main import create_app
from app.models import Base


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _test_database_url() -> str:
    return os.getenv("TEST_DATABASE_URL", "").strip()


@pytest.fixture(scope="session")
def real_db_url() -> str | None:
    """Chạy migration một lần cho cả phiên test khi dùng MySQL thật."""
    url = _test_database_url()
    if not url:
        return None
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_ROOT,
        env={**os.environ, "DATABASE_URL": url},
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"alembic upgrade head thất bại:\n{result.stdout}\n{result.stderr}")
    return url


@pytest.fixture
def db_engine(real_db_url: str | None) -> Iterator[Engine]:
    if real_db_url is None:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        yield engine
        engine.dispose()
        return

    engine = create_engine(real_db_url, **engine_options(real_db_url))
    yield engine
    # Dọn dữ liệu sau mỗi test, giữ schema và bảng alembic_version.
    with engine.begin() as connection:
        truncate_tables(connection, [t.name for t in Base.metadata.sorted_tables])
    engine.dispose()


@pytest.fixture
def db(db_engine: Engine) -> Iterator[Session]:
    session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    """Client HTTP cho app thật nhưng không có rate limit (không cần Redis, và đăng nhập nhiều
    lần trong một test không bị chính giới hạn đăng nhập chặn). Mọi request dùng chung session
    `db` với factory, nên dữ liệu test tạo ra thấy được ngay."""
    app = create_app(rate_limit=False, background_jobs=False)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
