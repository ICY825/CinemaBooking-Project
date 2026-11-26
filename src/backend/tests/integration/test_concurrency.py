"""Test đồng thời giữ ghế (SPEC mục 6, task 4.4). Chỉ chạy trên MySQL thật.

SQLite khoá cả database khi ghi nên không phản ánh khoá dòng của InnoDB; bộ test này bị bỏ
qua khi không đặt `TEST_DATABASE_URL`.
"""

from __future__ import annotations

import threading
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.common.enums import UserRole
from app.core.database import engine_options
from app.middleware.error_handler import AppError
from app.models import Reservation, ShowtimeSeat
from app.modules.bookings import service as bookings_service
from app.modules.bookings.schemas import ReservationCreate
from app.modules.showtimes import service as showtimes_service
from app.modules.showtimes.schemas import ShowtimeCreate
from app.modules.users import repository as users_repository
from tests.integration import factories as f


@pytest.fixture
def setup(db, real_db_url):
    if real_db_url is None:
        pytest.skip("cần MySQL thật (TEST_DATABASE_URL)")
    cinema = f.make_cinema(db)
    room = f.make_auditorium(db, cinema, rows="AB", cols=5)
    movie = f.make_movie(db)
    admin = f.make_user(db, UserRole.ADMIN)
    show = showtimes_service.create_showtime(
        db,
        actor_id=admin.id,
        body=ShowtimeCreate(
            movie_id=movie.id,
            auditorium_id=room.id,
            starts_at=datetime.now(UTC) + timedelta(days=1),
            base_price=Decimal(75000),
        ),
        ip=None,
    )
    seat_ids = sorted(s.id for s in room.seats)
    # Engine riêng đủ kết nối cho mọi luồng cùng lúc (pool mặc định chỉ 5 + 10).
    engine = create_engine(real_db_url, **engine_options(real_db_url), pool_size=60, max_overflow=0)
    yield show.id, seat_ids, sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def _race(make_session, attempts: list[tuple[int, list[int]]], showtime_id: int):
    """Mỗi phần tử `attempts` = (user_id, seat_ids), chạy cùng lúc trên một thread riêng với
    session/kết nối riêng. Trả danh sách (user_id, kết quả: id đơn hoặc mã lỗi)."""
    barrier = threading.Barrier(len(attempts))
    results: list[tuple[int, object]] = []
    lock = threading.Lock()

    def worker(user_id: int, seat_ids: list[int]) -> None:
        with make_session() as session:
            user = users_repository.get_by_id(session, user_id)
            body = ReservationCreate(showtime_id=showtime_id, seat_ids=seat_ids)
            barrier.wait()
            try:
                outcome: object = bookings_service.create_reservation(
                    session, user=user, body=body
                ).id
            except AppError as exc:
                session.rollback()
                outcome = exc.code
        with lock:
            results.append((user_id, outcome))

    threads = [threading.Thread(target=worker, args=a) for a in attempts]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return results


def test_fifty_users_same_seat_exactly_one_wins(db, setup):
    showtime_id, seat_ids, make_session = setup
    users = [f.make_user(db, UserRole.CUSTOMER).id for _ in range(50)]
    results = _race(make_session, [(u, [seat_ids[0]]) for u in users], showtime_id)

    outcomes = Counter("ok" if isinstance(r, int) else r for _, r in results)
    assert outcomes == {"ok": 1, "SEAT_TAKEN": 49}
    winner = next(r for _, r in results if isinstance(r, int))
    db.expire_all()
    seat = db.query(ShowtimeSeat).filter_by(showtime_id=showtime_id, seat_id=seat_ids[0]).one()
    assert (seat.status, seat.reservation_id) == ("held", winner)
    assert db.query(Reservation).count() == 1  # đơn thua bị rollback, không để lại rác


def test_overlapping_multi_seat_requests_never_double_book(db, setup):
    """30 khách giữ các cặp ghế chồng lấn nhau: mọi đơn thành công giữ đủ 2 ghế, không ghế nào
    thuộc hai đơn, tổng ghế giữ = 2 x số đơn thành công."""
    showtime_id, seat_ids, make_session = setup
    users = [f.make_user(db, UserRole.CUSTOMER).id for _ in range(30)]
    attempts = [(u, [seat_ids[i % 9], seat_ids[i % 9 + 1]]) for i, u in enumerate(users)]
    results = _race(make_session, attempts, showtime_id)

    winners = [r for _, r in results if isinstance(r, int)]
    assert winners, "phải có ít nhất một đơn thành công"
    assert all(r in ("SEAT_TAKEN",) for _, r in results if not isinstance(r, int))
    db.expire_all()
    held = db.query(ShowtimeSeat).filter_by(showtime_id=showtime_id, status="held").all()
    by_reservation = Counter(s.reservation_id for s in held)
    assert set(by_reservation) == set(winners)
    assert all(count == 2 for count in by_reservation.values())
    assert len(held) == 2 * len(winners)


def test_concurrent_duplicate_ipn_confirms_once(db, setup):
    """Cổng gửi lặp cùng một IPN thành công trên 10 luồng: đúng một lần xác nhận, số vé bằng số
    ghế, các lần còn lại là `duplicate`."""
    from app.core.config import settings
    from app.integrations.payments import mock
    from app.models import Ticket
    from app.modules.payments import repository as payments_repository
    from app.modules.payments import service as payments_service
    from app.modules.payments.schemas import MockIpn

    showtime_id, seat_ids, make_session = setup
    user = f.make_user(db, UserRole.CUSTOMER)
    with make_session() as session:
        row = users_repository.get_by_id(session, user.id)
        reservation = bookings_service.create_reservation(
            session,
            user=row,
            body=ReservationCreate(showtime_id=showtime_id, seat_ids=seat_ids[:2]),
        )
        payments_repository.create(
            session,
            reservation_id=reservation.id,
            provider="mock",
            amount=Decimal(reservation.total),
            idempotency_key="ipn-race",
        )
        session.commit()
    amount = int(reservation.total)
    body = MockIpn(
        txn_ref="ipn-race",
        transaction_id="TX-RACE",
        amount=amount,
        status="success",
        signature=mock.sign(settings.PAYMENT_MOCK_SECRET, "ipn-race", "TX-RACE", amount, "success"),
    )

    barrier = threading.Barrier(10)
    results: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        with make_session() as session:
            barrier.wait()
            outcome = payments_service.handle_mock_ipn(session, body).result
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert Counter(results) == {"confirmed": 1, "duplicate": 9}
    db.expire_all()
    assert db.query(Ticket).filter_by(reservation_id=reservation.id).count() == 2
    assert db.get(Reservation, reservation.id).status == "confirmed"
