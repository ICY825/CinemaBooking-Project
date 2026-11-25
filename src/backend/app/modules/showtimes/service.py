"""Use case suất chiếu. Hiện chỉ có truy vấn cho module khác (phim, rạp) hỏi "còn suất sắp
chiếu không"; CRUD suất chiếu, bảng giá làm ở task 3.1–3.2."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.modules.showtimes import repository as showtimes_repository


def upcoming_count_for_movie(db: Session, movie_id: int) -> int:
    """Số suất `scheduled` chưa kết thúc của phim."""
    return showtimes_repository.count_upcoming_for_movie(db, movie_id, datetime.now(UTC))


def upcoming_count_for_auditoriums(db: Session, auditorium_ids: Sequence[int]) -> int:
    """Số suất `scheduled` chưa kết thúc tại các phòng."""
    return showtimes_repository.count_upcoming_for_auditoriums(
        db, auditorium_ids, datetime.now(UTC)
    )
