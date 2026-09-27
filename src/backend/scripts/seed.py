"""Seed dữ liệu mẫu cho môi trường dev/demo.

    python scripts/seed.py            # chạy nhiều lần vẫn an toàn (bỏ qua bản ghi đã có)
    python scripts/seed.py --reset    # xoá toàn bộ dữ liệu rồi seed lại

Seed dùng model ORM (ADR-003: ORM chỉ còn cho schema, seed và test factory). Bộ dữ liệu lớn
≥ 2.000 bản ghi theo task 2.4 sẽ mở rộng file này.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.common.enums import AgeRating, SeatType, UserRole
from app.core.database import SessionLocal, engine
from app.core.security import hash_password
from app.models import Auditorium, Base, Cinema, Genre, Movie, Seat, User


DEMO_PASSWORD = "Cinema@123"
DEMO_ACCOUNTS = [
    ("admin@cinema.example.com", UserRole.ADMIN, "Quản trị viên"),
    ("staff@cinema.example.com", UserRole.STAFF, "Nhân viên quầy"),
    ("customer@cinema.example.com", UserRole.CUSTOMER, "Khách hàng demo"),
]

MOVIES = [
    ("Đào, Phở và Piano", 100, AgeRating.T13, ["Lịch sử", "Chiến tranh"]),
    ("Dune: Part Two", 166, AgeRating.T13, ["Khoa học viễn tưởng", "Phiêu lưu"]),
    ("Kung Fu Panda 4", 94, AgeRating.P, ["Hoạt hình", "Hài"]),
    ("Mai", 131, AgeRating.T18, ["Tâm lý", "Tình cảm"]),
]


def seat_template(rows: str, cols: int, vip_rows: str, couple_row: str | None) -> list[Seat]:
    """Ghế thường phía trước, VIP ở các hàng giữa, ghế đôi (số lượng bằng nửa) ở hàng cuối."""
    seats = []
    for row in rows:
        if row == couple_row:
            seats += [
                Seat(row_label=row, col_number=c, seat_type=SeatType.COUPLE)
                for c in range(1, cols // 2 + 1)
            ]
        else:
            kind = SeatType.VIP if row in vip_rows else SeatType.STANDARD
            seats += [Seat(row_label=row, col_number=c, seat_type=kind) for c in range(1, cols + 1)]
    return seats


def get_or_create(db: Session, model, defaults: dict | None = None, **lookup):
    obj = db.scalar(select(model).filter_by(**lookup))
    if obj is None:
        obj = model(**lookup, **(defaults or {}))
        db.add(obj)
        db.flush()
    return obj


def reset(db: Session) -> None:
    """Xoá dữ liệu mọi bảng nghiệp vụ, giữ schema và bảng `alembic_version`."""
    tables = [t.name for t in reversed(Base.metadata.sorted_tables)]
    if engine.dialect.name == "postgresql":
        joined = ", ".join(f'"{name}"' for name in tables)
        db.execute(text(f"TRUNCATE TABLE {joined} RESTART IDENTITY CASCADE"))
    else:
        for name in tables:
            db.execute(text(f'DELETE FROM "{name}"'))
    db.commit()


def run(db: Session) -> None:
    cinema = get_or_create(
        db,
        Cinema,
        name="Cinema Cầu Giấy",
        defaults={"city": "Hà Nội", "address": "241 Xuân Thủy, Cầu Giấy"},
    )
    rooms = [("Phòng 1", "ABCDEFGH", 12, "DEF", "H"), ("Phòng 2", "ABCDEF", 10, "CD", None)]
    for name, rows, cols, vip, couple in rooms:
        room = get_or_create(db, Auditorium, cinema_id=cinema.id, name=name)
        if not room.seats:
            room.seats = seat_template(rows, cols, vip, couple)

    for email, role, full_name in DEMO_ACCOUNTS:
        get_or_create(
            db,
            User,
            email=email,
            defaults={
                "password_hash": hash_password(DEMO_PASSWORD),
                "full_name": full_name,
                "role": role,
                "cinema_id": cinema.id if role == UserRole.STAFF else None,
            },
        )

    for title, minutes, age, genre_names in MOVIES:
        movie = get_or_create(
            db,
            Movie,
            title=title,
            defaults={
                "duration_minutes": minutes,
                "age_rating": age,
                "release_date": date(2026, 9, 1),
            },
        )
        if not movie.genres:
            movie.genres = [get_or_create(db, Genre, name=g) for g in genre_names]

    db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="xoá toàn bộ dữ liệu rồi seed lại")
    args = parser.parse_args()

    with SessionLocal() as session:
        if args.reset:
            reset(session)
        run(session)
    accounts = "|".join(email.split("@")[0] for email, _, _ in DEMO_ACCOUNTS)
    print(f"Seed xong. Tài khoản demo: {accounts}@cinema.example.com / {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
