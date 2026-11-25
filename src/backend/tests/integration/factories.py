"""Tạo dữ liệu test bằng model ORM (ADR-003: ORM chỉ còn cho schema, seed và test factory)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import count

from sqlalchemy.orm import Session

from app.common.enums import UserRole
from app.core.security import hash_password
from app.models import Auditorium, Cinema, Movie, Seat, Showtime, User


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


def make_movie(db: Session, title: str = "Phim Test", **kwargs) -> Movie:
    movie = Movie(title=title, duration_minutes=kwargs.pop("duration_minutes", 120), **kwargs)
    db.add(movie)
    db.commit()
    return movie


def make_auditorium(
    db: Session, cinema: Cinema, name: str = "Phòng 1", rows: str = "AB", cols: int = 3
) -> Auditorium:
    room = Auditorium(cinema_id=cinema.id, name=name)
    room.seats = [Seat(row_label=r, col_number=c) for r in rows for c in range(1, cols + 1)]
    db.add(room)
    db.commit()
    return room


def make_showtime(
    db: Session, movie: Movie, auditorium: Auditorium, *, starts_in: timedelta = timedelta(days=1)
) -> Showtime:
    starts_at = datetime.now(UTC) + starts_in
    showtime = Showtime(
        movie_id=movie.id,
        auditorium_id=auditorium.id,
        starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=movie.duration_minutes),
        base_price=Decimal("75000"),
    )
    db.add(showtime)
    db.commit()
    return showtime
