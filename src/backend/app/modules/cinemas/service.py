"""Use case rạp, phòng chiếu và template sơ đồ ghế (PRD F3, task 2.2).

Service sở hữu transaction: gọi repository, ghi audit trong cùng transaction rồi mới commit.

Sơ đồ ghế được lưu theo kiểu "đồng bộ" thay vì xoá hết rồi tạo lại: ghế cũ vẫn có thể nằm
trong vé của các suất đã chiếu (`showtime_seats.seat_id`), nên ghế không còn trong template mới
chỉ bị tắt (`is_active = false`), ghế cùng vị trí được giữ nguyên id.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.enums import SeatType
from app.common.utils import expect
from app.core.exceptions import (
    duplicate_resource,
    invalid_state,
    resource_not_found,
    version_conflict,
)
from app.modules.audit_logs.service import record_audit, snapshot
from app.modules.cinemas import repository as cinemas_repository
from app.modules.cinemas.repository import AuditoriumInfo, AuditoriumRow, CinemaRow, SeatRow
from app.modules.cinemas.schemas import (
    AuditoriumCreate,
    AuditoriumOut,
    AuditoriumUpdate,
    CinemaCreate,
    CinemaDetail,
    CinemaOut,
    CinemaUpdate,
    SeatMapOut,
    SeatMapUpdate,
    SeatOut,
    SeatRowOut,
)
from app.modules.showtimes import service as showtimes_service


_NULLABLE_CINEMA_FIELDS = {"phone"}


def _sent_fields(body: BaseModel, nullable: set[str]) -> dict[str, Any]:
    """Trường client thực sự gửi; `null` chỉ xoá được cột cho phép null (SPEC 3.1)."""
    return {
        key: value
        for key, value in body.model_dump(exclude_unset=True, exclude={"row_version"}).items()
        if value is not None or key in nullable
    }


def _cinema_view(cinema: CinemaRow) -> CinemaOut:
    return CinemaOut.model_validate(cinema, from_attributes=True)


def _auditorium_view(auditorium: AuditoriumRow) -> AuditoriumOut:
    return AuditoriumOut.model_validate(auditorium, from_attributes=True)


def _cinema_or_404(db: Session, cinema_id: int) -> CinemaRow:
    cinema = cinemas_repository.get(db, cinema_id)
    if cinema is None:
        raise resource_not_found("Rạp")
    return cinema


def _auditorium_or_404(db: Session, auditorium_id: int) -> AuditoriumRow:
    auditorium = cinemas_repository.get_auditorium(db, auditorium_id)
    if auditorium is None:
        raise resource_not_found("Phòng chiếu")
    return auditorium


def _ensure_no_upcoming_showtimes(db: Session, auditorium_ids: list[int], action: str) -> None:
    upcoming = showtimes_service.upcoming_count_for_auditoriums(db, auditorium_ids)
    if upcoming:
        raise invalid_state(
            f"Không thể {action}: còn {upcoming} suất chiếu chưa diễn ra, hãy huỷ suất trước."
        )


# ---- Dùng bởi module khác --------------------------------------------------------------


def cinema_exists(db: Session, cinema_id: int) -> bool:
    """Dùng bởi module users khi gán rạp cho nhân viên. Rạp đã xoá mềm coi như không tồn tại."""
    return cinemas_repository.exists(db, cinema_id)


def auditorium_infos(db: Session, auditorium_ids: Sequence[int]) -> dict[int, AuditoriumInfo]:
    """Tên phòng, tên rạp, thời gian dọn phòng theo id (gồm cả bản ghi đã xoá mềm)."""
    return cinemas_repository.auditorium_infos(db, list(dict.fromkeys(auditorium_ids)))


def active_auditorium(db: Session, auditorium_id: int) -> AuditoriumInfo | None:
    info = cinemas_repository.auditorium_infos(db, [auditorium_id]).get(auditorium_id)
    return info if info is not None and not info.is_deleted else None


def auditorium_ids_of_cinema(db: Session, cinema_id: int) -> list[int]:
    """Phòng chưa xoá của rạp; rạp không tồn tại thì danh sách rỗng."""
    return cinemas_repository.auditorium_ids_of_cinema(db, cinema_id)


def active_seats(db: Session, auditorium_id: int) -> list[SeatRow]:
    """Ghế đang dùng của phòng, theo thứ tự hiển thị (sinh tồn kho ghế cho suất chiếu)."""
    return cinemas_repository.list_seats(db, auditorium_id, active_only=True)


def seats_by_id(db: Session, auditorium_id: int) -> dict[int, SeatRow]:
    """Mọi ghế của phòng kể cả ghế đã tắt (suất cũ vẫn có thể tham chiếu)."""
    return {s.id: s for s in cinemas_repository.list_seats(db, auditorium_id, active_only=False)}


def lock_auditorium(db: Session, auditorium_id: int) -> None:
    """Xếp hàng các thao tác lên lịch trên cùng phòng (xem repository)."""
    cinemas_repository.lock_auditorium(db, auditorium_id)


# ---- Rạp -------------------------------------------------------------------------------


def list_cinemas(db: Session, *, city: str | None) -> list[CinemaOut]:
    return [_cinema_view(row) for row in cinemas_repository.list_active(db, city=city)]


def get_cinema(db: Session, cinema_id: int) -> CinemaDetail:
    cinema = _cinema_or_404(db, cinema_id)
    auditoriums = cinemas_repository.list_auditoriums(db, cinema_id)
    return CinemaDetail(
        **_cinema_view(cinema).model_dump(),
        auditoriums=[_auditorium_view(a) for a in auditoriums],
    )


def _duplicate_cinema() -> Exception:
    return duplicate_resource("name", "Tên rạp đã được sử dụng.")


def create_cinema(db: Session, *, actor_id: int, body: CinemaCreate, ip: str | None) -> CinemaOut:
    if cinemas_repository.name_taken(db, body.name):
        raise _duplicate_cinema()
    try:
        cinema_id = cinemas_repository.create(db, body.model_dump())
    except IntegrityError as exc:
        db.rollback()
        raise _duplicate_cinema() from exc
    cinema = expect(cinemas_repository.get(db, cinema_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="cinema.create",
        entity_type="cinemas",
        entity_id=cinema_id,
        after=snapshot(cinema),
        ip=ip,
    )
    db.commit()
    return _cinema_view(cinema)


def update_cinema(
    db: Session, *, actor_id: int, cinema_id: int, body: CinemaUpdate, ip: str | None
) -> CinemaOut:
    before = _cinema_or_404(db, cinema_id)
    changes = _sent_fields(body, _NULLABLE_CINEMA_FIELDS)
    if "name" in changes and cinemas_repository.name_taken(
        db, changes["name"], exclude_id=cinema_id
    ):
        raise _duplicate_cinema()
    try:
        updated_ok = cinemas_repository.update_fields(db, cinema_id, body.row_version, changes)
    except IntegrityError as exc:
        db.rollback()
        raise _duplicate_cinema() from exc
    if not updated_ok:
        db.rollback()
        raise version_conflict()
    cinema = expect(cinemas_repository.get(db, cinema_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="cinema.update",
        entity_type="cinemas",
        entity_id=cinema_id,
        before=snapshot(before),
        after=snapshot(cinema),
        ip=ip,
    )
    db.commit()
    return _cinema_view(cinema)


def delete_cinema(db: Session, *, actor_id: int, cinema_id: int, ip: str | None) -> None:
    """Xoá mềm rạp và các phòng của rạp. Không xoá khi còn suất sắp chiếu."""
    cinema = _cinema_or_404(db, cinema_id)
    _ensure_no_upcoming_showtimes(
        db, cinemas_repository.auditorium_ids_of_cinema(db, cinema_id), "xoá rạp"
    )
    cinemas_repository.soft_delete(db, cinema_id)
    record_audit(
        db,
        actor_id=actor_id,
        action="cinema.delete",
        entity_type="cinemas",
        entity_id=cinema_id,
        before=snapshot(cinema),
        ip=ip,
    )
    db.commit()


# ---- Phòng chiếu -----------------------------------------------------------------------


def list_auditoriums(db: Session, cinema_id: int) -> list[AuditoriumOut]:
    _cinema_or_404(db, cinema_id)
    return [_auditorium_view(a) for a in cinemas_repository.list_auditoriums(db, cinema_id)]


def get_auditorium(db: Session, auditorium_id: int) -> AuditoriumOut:
    return _auditorium_view(_auditorium_or_404(db, auditorium_id))


def _duplicate_auditorium() -> Exception:
    return duplicate_resource("name", "Rạp đã có phòng chiếu cùng tên.")


def create_auditorium(
    db: Session, *, actor_id: int, cinema_id: int, body: AuditoriumCreate, ip: str | None
) -> AuditoriumOut:
    _cinema_or_404(db, cinema_id)
    if cinemas_repository.auditorium_name_taken(db, cinema_id, body.name):
        raise _duplicate_auditorium()
    try:
        auditorium_id = cinemas_repository.create_auditorium(
            db, cinema_id, body.name, body.cleaning_minutes
        )
    except IntegrityError as exc:
        db.rollback()
        raise _duplicate_auditorium() from exc
    auditorium = expect(cinemas_repository.get_auditorium(db, auditorium_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="auditorium.create",
        entity_type="auditoriums",
        entity_id=auditorium_id,
        after=snapshot(auditorium),
        ip=ip,
    )
    db.commit()
    return _auditorium_view(auditorium)


def update_auditorium(
    db: Session, *, actor_id: int, auditorium_id: int, body: AuditoriumUpdate, ip: str | None
) -> AuditoriumOut:
    before = _auditorium_or_404(db, auditorium_id)
    changes = _sent_fields(body, set())
    if "name" in changes and cinemas_repository.auditorium_name_taken(
        db, before.cinema_id, changes["name"], exclude_id=auditorium_id
    ):
        raise _duplicate_auditorium()
    try:
        updated_ok = cinemas_repository.update_auditorium(
            db, auditorium_id, body.row_version, changes
        )
    except IntegrityError as exc:
        db.rollback()
        raise _duplicate_auditorium() from exc
    if not updated_ok:
        db.rollback()
        raise version_conflict()
    auditorium = expect(cinemas_repository.get_auditorium(db, auditorium_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="auditorium.update",
        entity_type="auditoriums",
        entity_id=auditorium_id,
        before=snapshot(before),
        after=snapshot(auditorium),
        ip=ip,
    )
    db.commit()
    return _auditorium_view(auditorium)


def delete_auditorium(db: Session, *, actor_id: int, auditorium_id: int, ip: str | None) -> None:
    auditorium = _auditorium_or_404(db, auditorium_id)
    _ensure_no_upcoming_showtimes(db, [auditorium_id], "xoá phòng chiếu")
    cinemas_repository.soft_delete_auditorium(db, auditorium_id)
    record_audit(
        db,
        actor_id=actor_id,
        action="auditorium.delete",
        entity_type="auditoriums",
        entity_id=auditorium_id,
        before=snapshot(auditorium),
        ip=ip,
    )
    db.commit()


# ---- Sơ đồ ghế -------------------------------------------------------------------------


def get_seat_map(db: Session, auditorium_id: int) -> SeatMapOut:
    """Sơ đồ công khai: chỉ ghế đang dùng, nhóm theo hàng."""
    auditorium = _auditorium_or_404(db, auditorium_id)
    seats = cinemas_repository.list_seats(db, auditorium_id, active_only=True)

    rows: list[SeatRowOut] = []
    for seat in seats:
        if not rows or rows[-1].row_label != seat.row_label:
            rows.append(SeatRowOut(row_label=seat.row_label, seats=[]))
        rows[-1].seats.append(
            SeatOut(id=seat.id, col_number=seat.col_number, seat_type=SeatType(seat.seat_type))
        )
    counts = Counter(SeatType(seat.seat_type) for seat in seats)
    return SeatMapOut(
        auditorium=_auditorium_view(auditorium),
        total_seats=len(seats),
        seat_counts={seat_type: counts.get(seat_type, 0) for seat_type in SeatType},
        rows=rows,
    )


def replace_seat_map(
    db: Session, *, actor_id: int, auditorium_id: int, body: SeatMapUpdate, ip: str | None
) -> SeatMapOut:
    """Đồng bộ ghế của phòng theo template mới (xem docstring module)."""
    auditorium = _auditorium_or_404(db, auditorium_id)
    # Suất đã lên lịch đã sinh tồn kho ghế theo sơ đồ cũ; đổi sơ đồ lúc này làm lệch vé.
    _ensure_no_upcoming_showtimes(db, [auditorium_id], "sửa sơ đồ ghế")

    # Kiểm và tăng row_version của phòng trước: hai admin cùng sửa thì người sau nhận 409.
    if not cinemas_repository.update_auditorium(db, auditorium_id, body.row_version, {}):
        db.rollback()
        raise version_conflict()

    existing = {
        (s.row_label, s.col_number): s
        for s in cinemas_repository.list_seats(db, auditorium_id, active_only=False)
    }
    wanted = {(s.row_label, s.col_number): s.seat_type.value for s in body.resolved_seats()}

    to_insert = [
        {"row_label": row, "col_number": col, "seat_type": seat_type}
        for (row, col), seat_type in wanted.items()
        if (row, col) not in existing
    ]
    to_update = []
    for position, seat in existing.items():
        seat_type = wanted.get(position)
        if seat_type is None:
            if seat.is_active:
                to_update.append({"id": seat.id, "seat_type": seat.seat_type, "is_active": False})
        elif seat_type != seat.seat_type or not seat.is_active:
            to_update.append({"id": seat.id, "seat_type": seat_type, "is_active": True})

    cinemas_repository.update_seats(db, to_update)
    cinemas_repository.insert_seats(db, auditorium_id, to_insert)

    before_count = sum(1 for s in existing.values() if s.is_active)
    record_audit(
        db,
        actor_id=actor_id,
        action="auditorium.seat_map",
        entity_type="auditoriums",
        entity_id=auditorium_id,
        before={"seat_count": before_count, "row_version": auditorium.row_version},
        after={
            "seat_count": len(wanted),
            "inserted": len(to_insert),
            "changed": sum(1 for c in to_update if c["is_active"]),
            "deactivated": sum(1 for c in to_update if not c["is_active"]),
        },
        ip=ip,
    )
    db.commit()
    return get_seat_map(db, auditorium_id)
