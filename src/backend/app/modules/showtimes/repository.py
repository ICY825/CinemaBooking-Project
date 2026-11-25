"""Truy vấn bảng `showtimes`. Chủ sở hữu: module showtimes. SQL tay + dataclass (ADR-003).

Hiện chỉ có các truy vấn đếm suất sắp chiếu mà module phim/rạp cần trước khi xoá phim, xoá
phòng hoặc sửa sơ đồ ghế; CRUD suất chiếu làm ở task 3.1.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.enums import ShowtimeStatus


def count_upcoming_for_movie(db: Session, movie_id: int, now: datetime) -> int:
    return int(
        sql.scalar(
            db,
            """
            SELECT COUNT(*) FROM showtimes
            WHERE movie_id = :movie_id AND status = :status AND ends_at > :now
            """,
            movie_id=movie_id,
            status=ShowtimeStatus.SCHEDULED,
            now=now,
        )
        or 0
    )


def count_upcoming_for_auditoriums(
    db: Session, auditorium_ids: Sequence[int], now: datetime
) -> int:
    if not auditorium_ids:
        return 0
    placeholders, params = sql.in_params("auditorium_id", auditorium_ids)
    return int(
        sql.scalar(
            db,
            f"""
            SELECT COUNT(*) FROM showtimes
            WHERE auditorium_id IN ({placeholders}) AND status = :status AND ends_at > :now
            """,
            status=ShowtimeStatus.SCHEDULED,
            now=now,
            **params,
        )
        or 0
    )
