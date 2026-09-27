"""Use case rạp. Hiện chỉ đọc (gán rạp cho nhân viên, bộ lọc công khai); CRUD rạp/phòng và
editor sơ đồ ghế làm ở task 2.2."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.modules.cinemas import repository as cinemas_repository
from app.modules.cinemas.schemas import CinemaOut


def list_cinemas(db: Session, *, city: str | None) -> list[CinemaOut]:
    return [
        CinemaOut.model_validate(row, from_attributes=True)
        for row in cinemas_repository.list_active(db, city=city)
    ]


def cinema_exists(db: Session, cinema_id: int) -> bool:
    """Dùng bởi module users khi gán rạp cho nhân viên. Rạp đã xoá mềm coi như không tồn tại."""
    return cinemas_repository.exists(db, cinema_id)
