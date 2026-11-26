"""Seed dữ liệu mẫu cho môi trường dev/demo.

    python scripts/seed.py            # chạy nhiều lần vẫn an toàn (bỏ qua bản ghi đã có)
    python scripts/seed.py --reset    # xoá toàn bộ dữ liệu rồi seed lại
    python scripts/seed.py --large    # thêm bộ dữ liệu lớn (task 2.4): rạp, phòng, ghế,
                                      # phim, khách hàng, suất chiếu 2 ngày tới

Danh mục và tài khoản dùng model ORM (ADR-003: ORM chỉ còn cho schema, seed và test factory).
Suất chiếu tạo qua `showtimes_service.create_showtime` để giá ghế và kiểm tra trùng lịch giống
hệt khi gọi API. Bộ `--large` sinh ngẫu nhiên với seed cố định nên chạy lại cho cùng kết quả.
"""

from __future__ import annotations

import argparse
import random
import sys
import unicodedata
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.enums import AgeRating, DayType, DiscountType, ScreenFormat, SeatType, UserRole
from app.core.constants import LOCAL_TZ
from app.core.database import SessionLocal, truncate_tables
from app.core.security import hash_password
from app.middleware.error_handler import AppError
from app.models import (
    Auditorium,
    Base,
    Cinema,
    Combo,
    Genre,
    Holiday,
    Movie,
    PriceRule,
    Seat,
    User,
    Voucher,
)
from app.modules.showtimes import service as showtimes_service
from app.modules.showtimes.schemas import ShowtimeCreate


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

# Giá gốc theo định dạng (SPEC mục 7: base_price theo định dạng); phụ thu nằm trong bảng giá.
BASE_PRICE = {ScreenFormat.F2D: 75000, ScreenFormat.F3D: 95000, ScreenFormat.IMAX: 130000}

# (tên, tiêu chí, phụ thu, priority). Nhóm ghế và nhóm thời gian tính riêng (pricing.py).
PRICE_RULES = [
    ("Ghế VIP", {"seat_type": SeatType.VIP}, 20000, 0),
    ("Ghế đôi", {"seat_type": SeatType.COUPLE}, 80000, 0),
    ("Suất sáng trước 10:00", {"time_to": time(10, 0)}, -15000, 0),
    ("Suất tối 18:00-23:00", {"time_from": time(18, 0), "time_to": time(23, 0)}, 10000, 0),
    ("Cuối tuần", {"day_type": DayType.WEEKEND}, 15000, 1),
    (
        "Tối cuối tuần",
        {"day_type": DayType.WEEKEND, "time_from": time(18, 0), "time_to": time(23, 0)},
        25000,
        2,
    ),
    ("Ngày lễ", {"day_type": DayType.HOLIDAY}, 30000, 3),
]

HOLIDAYS = [
    (date(2026, 9, 2), "Quốc khánh"),
    (date(2027, 1, 1), "Tết Dương lịch"),
    *[(date(2027, 2, d), "Tết Nguyên đán") for d in range(5, 10)],
    (date(2027, 4, 16), "Giỗ Tổ Hùng Vương"),
    (date(2027, 4, 30), "Ngày Giải phóng miền Nam"),
    (date(2027, 5, 1), "Quốc tế Lao động"),
]


COMBOS = [
    ("Bắp ngọt lớn", "1 bắp ngọt cỡ lớn", 55000),
    ("Combo 1 bắp 2 nước", "1 bắp lớn + 2 nước ngọt 22oz", 99000),
    ("Combo gia đình", "2 bắp lớn + 4 nước ngọt 22oz", 179000),
]

# (mã, mô tả, loại, giá trị, giảm tối đa, đơn tối thiểu)
VOUCHERS = [
    ("CHAOBAN", "Giảm 10% cho khách mới, tối đa 30.000đ", DiscountType.PERCENT, 10, 30000, 0),
    ("GIAM20K", "Giảm 20.000đ cho đơn từ 150.000đ", DiscountType.AMOUNT, 20000, None, 150000),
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
    truncate_tables(db.connection(), [t.name for t in Base.metadata.sorted_tables])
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

    seed_pricing_and_promotions(db)
    db.commit()

    # Vài suất ngày mai để `GET /showtimes` có dữ liệu ngay.
    admin = db.scalar(select(User).filter_by(email=DEMO_ACCOUNTS[0][0]))
    movies = db.scalars(select(Movie).where(Movie.title.in_([m[0] for m in MOVIES]))).all()
    schedule_days(db, admin.id, cinema.auditoriums, list(movies), days=1, slots=(10, 14, 19))


def seed_pricing_and_promotions(db: Session) -> None:
    for name, criteria, surcharge, priority in PRICE_RULES:
        get_or_create(
            db,
            PriceRule,
            name=name,
            defaults={**criteria, "surcharge": Decimal(surcharge), "priority": priority},
        )
    for day, name in HOLIDAYS:
        get_or_create(db, Holiday, day=day, defaults={"name": name})
    for name, description, price in COMBOS:
        get_or_create(
            db, Combo, name=name, defaults={"description": description, "price": Decimal(price)}
        )
    for code, description, kind, value, cap, minimum in VOUCHERS:
        get_or_create(
            db,
            Voucher,
            code=code,
            defaults={
                "description": description,
                "discount_type": kind,
                "discount_value": Decimal(value),
                "max_discount": Decimal(cap) if cap is not None else None,
                "min_subtotal": Decimal(minimum),
            },
        )


def schedule_days(
    db: Session,
    admin_id: int,
    rooms: Iterable[Auditorium],
    movies: list[Movie],
    *,
    days: int,
    slots: tuple[int, ...],
) -> int:
    """Xếp suất cho `days` ngày tới (bắt đầu từ ngày mai, giờ Việt Nam) ở các khung giờ `slots`.
    Suất trùng lịch (đã seed trước đó) bị bỏ qua, nên chạy lại vẫn an toàn."""
    created = 0
    today = datetime.now(LOCAL_TZ).date()
    formats = list(BASE_PRICE)
    rooms = list(rooms)
    for day_offset in range(1, days + 1):
        day = today + timedelta(days=day_offset)
        showing = [
            m
            for m in movies
            if (m.release_date is None or m.release_date <= day)
            and (m.end_date is None or m.end_date >= day)
        ]
        if not showing:
            continue
        for room_index, room in enumerate(rooms):
            for slot_index, hour in enumerate(slots):
                movie = showing[(room_index * len(slots) + slot_index + day_offset) % len(showing)]
                fmt = formats[(room.id + slot_index) % len(formats)]
                body = ShowtimeCreate(
                    movie_id=movie.id,
                    auditorium_id=room.id,
                    starts_at=datetime.combine(day, time(hour, 0), tzinfo=LOCAL_TZ),
                    format=fmt,
                    base_price=Decimal(BASE_PRICE[fmt]),
                )
                try:
                    showtimes_service.create_showtime(db, actor_id=admin_id, body=body, ip=None)
                    created += 1
                except AppError:
                    db.rollback()  # trùng lịch (đã seed trước đó) hoặc phòng chưa có ghế
    return created


# ---- Bộ dữ liệu lớn (task 2.4) ---------------------------------------------------------

CITIES = {
    "Hà Nội": ["Hoàn Kiếm", "Long Biên", "Hà Đông"],
    "Hồ Chí Minh": ["Quận 1", "Quận 7", "Thủ Đức"],
    "Đà Nẵng": ["Hải Châu", "Sơn Trà"],
}
GENRES = [
    "Hành động",
    "Hài",
    "Kinh dị",
    "Hoạt hình",
    "Tâm lý",
    "Tình cảm",
    "Khoa học viễn tưởng",
    "Phiêu lưu",
    "Lịch sử",
    "Gia đình",
    "Tài liệu",
    "Âm nhạc",
]
TITLE_HEADS = ["Bóng", "Đêm", "Biển", "Lửa", "Gió", "Mùa", "Thành Phố", "Ký Ức", "Hành Trình"]
TITLE_TAILS = ["Cuối Cùng", "Phương Nam", "Không Ngủ", "Trở Lại", "Vô Tận", "Thất Lạc", "Rực Cháy"]
LARGE_CUSTOMERS = 500
LARGE_MOVIES = 60


def _ascii(text: str) -> str:
    """Bỏ dấu tiếng Việt để dùng trong email."""
    text = text.replace("đ", "d").replace("Đ", "D")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def run_large(db: Session, seed: int) -> None:
    """Mỗi phần dùng một bộ sinh số riêng và luôn rút đủ số dù bản ghi đã có hay chưa, nên chạy
    lại cho đúng cùng dữ liệu (không sinh thêm phim/phòng mới)."""
    rng_cinemas, rng_users, rng_movies = (random.Random(seed + i) for i in range(3))  # noqa: S311
    admin = db.scalar(select(User).filter_by(email=DEMO_ACCOUNTS[0][0]))
    password_hash = hash_password(DEMO_PASSWORD)  # bcrypt chậm: dùng chung cho tài khoản mẫu

    genres = [get_or_create(db, Genre, name=name) for name in GENRES]

    rooms: list[Auditorium] = []
    for city, districts in CITIES.items():
        for district in districts:
            cinema = get_or_create(
                db,
                Cinema,
                name=f"Cinema {district}",
                defaults={
                    "city": city,
                    "address": f"{rng_cinemas.randint(1, 300)} Trần Phú, {district}",
                },
            )
            for n in range(1, rng_cinemas.randint(4, 6) + 1):
                rows = "ABCDEFGHIJKL"[: rng_cinemas.randint(7, 11)]
                cols = rng_cinemas.choice((10, 12, 14))
                room = get_or_create(db, Auditorium, cinema_id=cinema.id, name=f"Phòng {n}")
                if not room.seats:
                    middle = len(rows) // 2
                    room.seats = seat_template(rows, cols, rows[middle - 1 : middle + 2], rows[-1])
                rooms.append(room)
            slug = _ascii(district).lower().replace(" ", "")
            for n in (1, 2):
                get_or_create(
                    db,
                    User,
                    email=f"staff{n}.{slug}@cinema.example.com",
                    defaults={
                        "password_hash": password_hash,
                        "full_name": f"Nhân viên {n} {district}",
                        "role": UserRole.STAFF,
                        "cinema_id": cinema.id,
                    },
                )
    db.flush()

    existing_emails = set(
        db.scalars(select(User.email).where(User.email.like("khach%@example.com")))
    )
    for i in range(1, LARGE_CUSTOMERS + 1):
        phone = f"09{rng_users.randint(10_000_000, 99_999_999)}"
        points = rng_users.randint(0, 2000)
        email = f"khach{i:04d}@example.com"
        if email not in existing_emails:
            db.add(
                User(
                    email=email,
                    password_hash=password_hash,
                    full_name=f"Khách hàng {i:04d}",
                    phone=phone,
                    role=UserRole.CUSTOMER,
                    loyalty_points=points,
                )
            )

    today = datetime.now(LOCAL_TZ).date()
    movies: list[Movie] = []
    for i in range(1, LARGE_MOVIES + 1):
        # Ngày khởi chiếu tính lệch so với hôm nay nên không đưa vào tiêu chí tìm bản ghi cũ.
        release = today + timedelta(days=rng_movies.randint(-90, 30))
        title = f"{rng_movies.choice(TITLE_HEADS)} {rng_movies.choice(TITLE_TAILS)} ({i:02d})"
        defaults = {
            "description": "Phim mẫu sinh tự động cho dữ liệu demo.",
            "duration_minutes": rng_movies.randint(85, 170),
            "age_rating": rng_movies.choice(list(AgeRating)),
            "rating": Decimal(rng_movies.randint(50, 95)) / 10,
            "language": rng_movies.choice(["Tiếng Việt", "Tiếng Anh", "Tiếng Hàn"]),
            "director": f"Đạo diễn {rng_movies.randint(1, 40):02d}",
            "release_date": release,
            "end_date": release + timedelta(days=rng_movies.choice((30, 45, 60, 90))),
        }
        movie_genres = rng_movies.sample(genres, k=rng_movies.randint(1, 3))
        movie = get_or_create(db, Movie, title=title, defaults=defaults)
        if not movie.genres:
            movie.genres = movie_genres
        movies.append(movie)
    db.commit()

    created = schedule_days(db, admin.id, rooms, movies, days=2, slots=(9, 13, 17, 21))
    print(f"Đã xếp thêm {created} suất chiếu cho 2 ngày tới.")


def print_counts(db: Session) -> None:
    counts = {
        t.name: db.scalar(select(func.count()).select_from(t)) or 0
        for t in Base.metadata.sorted_tables
    }
    print("Số bản ghi:", ", ".join(f"{name}={n}" for name, n in counts.items() if n))
    total = sum(counts.values())
    print(f"Tổng {total} bản ghi; không tính showtime_seats: {total - counts['showtime_seats']}")


def main() -> None:
    # Console Windows mặc định cp1252, không in được tiếng Việt.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="xoá toàn bộ dữ liệu rồi seed lại")
    parser.add_argument(
        "--large", action="store_true", help="thêm bộ dữ liệu lớn (≥ 2.000 bản ghi, task 2.4)"
    )
    args = parser.parse_args()

    with SessionLocal() as session:
        if args.reset:
            reset(session)
        run(session)
        if args.large:
            run_large(session, seed=2026)
        print_counts(session)
    accounts = "|".join(email.split("@")[0] for email, _, _ in DEMO_ACCOUNTS)
    print(f"Seed xong. Tài khoản demo: {accounts}@cinema.example.com / {DEMO_PASSWORD}")


if __name__ == "__main__":
    main()
