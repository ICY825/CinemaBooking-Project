"""Use case danh mục phim và thể loại (PRD F2.1, task 2.1).

Service sở hữu transaction: gọi repository, ghi audit trong cùng transaction rồi mới commit.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.enums import AgeRating
from app.common.schemas.pagination import Page
from app.common.utils import expect
from app.common.utils.pagination import PageParams
from app.core.constants import LOCAL_TZ
from app.core.exceptions import (
    duplicate_resource,
    invalid_state,
    resource_not_found,
    validation_error,
    version_conflict,
)
from app.modules.audit_logs.service import record_audit, snapshot
from app.modules.movies import repository as movies_repository
from app.modules.movies.repository import GenreRow, MovieRow
from app.modules.movies.schemas import (
    GenreIn,
    GenreOut,
    MovieCreate,
    MovieOut,
    MovieStatus,
    MovieUpdate,
)
from app.modules.showtimes import service as showtimes_service


# Cột bắt buộc (NOT NULL): `null` trong PATCH bị bỏ qua thay vì xoá (SPEC 3.1).
_REQUIRED_FIELDS = {"title", "duration_minutes", "age_rating"}


def local_today() -> date:
    return datetime.now(LOCAL_TZ).date()


def movie_status(movie: MovieRow, today: date) -> MovieStatus:
    """Cùng quy tắc với `movies_repository.STATUS_CLAUSES`."""
    if movie.end_date is not None and movie.end_date < today:
        return MovieStatus.ENDED
    if movie.release_date is not None and movie.release_date <= today:
        return MovieStatus.NOW_SHOWING
    return MovieStatus.COMING_SOON


def _to_view(movie: MovieRow, genres: list[GenreRow], today: date) -> MovieOut:
    return MovieOut(
        id=movie.id,
        title=movie.title,
        description=movie.description,
        duration_minutes=movie.duration_minutes,
        age_rating=AgeRating(movie.age_rating),
        rating=float(movie.rating) if movie.rating is not None else None,
        language=movie.language,
        director=movie.director,
        release_date=movie.release_date,
        end_date=movie.end_date,
        poster_url=movie.poster_url,
        trailer_url=movie.trailer_url,
        status=movie_status(movie, today),
        genres=[GenreOut(id=g.id, name=g.name) for g in genres],
        row_version=movie.row_version,
        created_at=movie.created_at,
        updated_at=movie.updated_at,
    )


def _view(db: Session, movie: MovieRow) -> MovieOut:
    genres = movies_repository.genres_by_movie(db, [movie.id])[movie.id]
    return _to_view(movie, genres, local_today())


def _audit_snapshot(db: Session, movie: MovieRow) -> dict[str, Any]:
    genres = movies_repository.genres_by_movie(db, [movie.id])[movie.id]
    return {**snapshot(movie), "genre_ids": [g.id for g in genres]}


def _check_genres(db: Session, genre_ids: list[int]) -> list[int]:
    unique_ids = list(dict.fromkeys(genre_ids))
    missing = sorted(set(unique_ids) - movies_repository.existing_genre_ids(db, unique_ids))
    if missing:
        raise validation_error(
            "Thể loại không tồn tại.",
            [
                {
                    "location": ["body", "genre_ids"],
                    "message": f"Không có thể loại id {missing}",
                    "type": "not_found",
                }
            ],
        )
    return unique_ids


def _get_or_404(db: Session, movie_id: int) -> MovieRow:
    movie = movies_repository.get(db, movie_id)
    if movie is None:
        raise resource_not_found("Phim")
    return movie


# ---- Dùng bởi module khác --------------------------------------------------------------


def active_movie(db: Session, movie_id: int) -> MovieRow | None:
    """Phim chưa xoá mềm (module suất chiếu lấy thời lượng, ngày kết thúc chiếu)."""
    return movies_repository.get(db, movie_id)


def movies_by_id(db: Session, movie_ids: list[int]) -> dict[int, MovieRow]:
    """Gồm cả phim đã xoá mềm, để hiển thị suất chiếu cũ."""
    return {m.id: m for m in movies_repository.get_many(db, list(dict.fromkeys(movie_ids)))}


# ---- Đọc (công khai) -------------------------------------------------------------------


def list_movies(
    db: Session,
    *,
    page_params: PageParams,
    q: str | None,
    genre_id: int | None,
    age_rating: AgeRating | None,
    status: MovieStatus | None,
    sort: str,
) -> Page[MovieOut]:
    today = local_today()
    items, total = movies_repository.list_page(
        db,
        page_params,
        today=today,
        sort=sort,
        q=q.strip() if q and q.strip() else None,
        genre_id=genre_id,
        age_rating=age_rating.value if age_rating else None,
        status=status.value if status else None,
    )
    genres = movies_repository.genres_by_movie(db, [m.id for m in items])
    return Page(
        items=[_to_view(m, genres[m.id], today) for m in items],
        page=page_params.page,
        page_size=page_params.page_size,
        total=total,
    )


def get_movie(db: Session, movie_id: int) -> MovieOut:
    return _view(db, _get_or_404(db, movie_id))


# ---- Ghi (admin, quyền catalog.manage) -------------------------------------------------


def create_movie(db: Session, *, actor_id: int, body: MovieCreate, ip: str | None) -> MovieOut:
    genre_ids = _check_genres(db, body.genre_ids)
    fields = body.model_dump(exclude={"genre_ids"})
    movie_id = movies_repository.create(db, fields)
    movies_repository.replace_genres(db, movie_id, genre_ids)
    movie = expect(movies_repository.get(db, movie_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="movie.create",
        entity_type="movies",
        entity_id=movie_id,
        after=_audit_snapshot(db, movie),
        ip=ip,
    )
    db.commit()
    return _view(db, movie)


def update_movie(
    db: Session, *, actor_id: int, movie_id: int, body: MovieUpdate, ip: str | None
) -> MovieOut:
    before = _get_or_404(db, movie_id)
    sent = body.model_dump(exclude_unset=True, exclude={"row_version", "genre_ids"})
    changes = {k: v for k, v in sent.items() if v is not None or k not in _REQUIRED_FIELDS}

    release_date = changes.get("release_date", before.release_date)
    end_date = changes.get("end_date", before.end_date)
    if release_date and end_date and end_date < release_date:
        raise validation_error(
            "Ngày kết thúc chiếu phải sau hoặc bằng ngày khởi chiếu.",
            [
                {
                    "location": ["body", "end_date"],
                    "message": "Ngày kết thúc chiếu phải sau hoặc bằng ngày khởi chiếu",
                    "type": "value_error",
                }
            ],
        )
    genre_ids = _check_genres(db, body.genre_ids) if body.genre_ids is not None else None
    before_snapshot = _audit_snapshot(db, before)

    # Luôn tăng row_version kể cả khi chỉ đổi thể loại, để client khác biết phim đã đổi.
    if not movies_repository.update_fields(db, movie_id, body.row_version, changes):
        db.rollback()
        raise version_conflict()
    if genre_ids is not None:
        movies_repository.replace_genres(db, movie_id, genre_ids)

    movie = expect(movies_repository.get(db, movie_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="movie.update",
        entity_type="movies",
        entity_id=movie_id,
        before=before_snapshot,
        after=_audit_snapshot(db, movie),
        ip=ip,
    )
    db.commit()
    return _view(db, movie)


def delete_movie(db: Session, *, actor_id: int, movie_id: int, ip: str | None) -> None:
    """Xoá mềm: phim cũ vẫn còn trong vé/báo cáo. Không xoá khi còn suất sắp chiếu."""
    movie = _get_or_404(db, movie_id)
    upcoming = showtimes_service.upcoming_count_for_movie(db, movie_id)
    if upcoming:
        raise invalid_state(f"Phim còn {upcoming} suất chiếu chưa diễn ra, hãy huỷ suất trước.")
    before_snapshot = _audit_snapshot(db, movie)
    if not movies_repository.soft_delete(db, movie_id):
        db.rollback()
        raise resource_not_found("Phim")
    record_audit(
        db,
        actor_id=actor_id,
        action="movie.delete",
        entity_type="movies",
        entity_id=movie_id,
        before=before_snapshot,
        ip=ip,
    )
    db.commit()


# ---- Thể loại --------------------------------------------------------------------------


def list_genres(db: Session) -> list[GenreOut]:
    return [GenreOut(id=g.id, name=g.name) for g in movies_repository.list_genres(db)]


def _genre_or_404(db: Session, genre_id: int) -> GenreRow:
    genre = movies_repository.get_genre(db, genre_id)
    if genre is None:
        raise resource_not_found("Thể loại")
    return genre


def _duplicate_genre() -> Exception:
    return duplicate_resource("name", "Thể loại đã tồn tại.")


def create_genre(db: Session, *, actor_id: int, body: GenreIn, ip: str | None) -> GenreOut:
    if movies_repository.genre_name_taken(db, body.name):
        raise _duplicate_genre()
    try:
        genre_id = movies_repository.create_genre(db, body.name)
    except IntegrityError as exc:  # hai request tạo cùng tên đồng thời
        db.rollback()
        raise _duplicate_genre() from exc
    record_audit(
        db,
        actor_id=actor_id,
        action="genre.create",
        entity_type="genres",
        entity_id=genre_id,
        after={"id": genre_id, "name": body.name},
        ip=ip,
    )
    db.commit()
    return GenreOut(id=genre_id, name=body.name)


def rename_genre(
    db: Session, *, actor_id: int, genre_id: int, body: GenreIn, ip: str | None
) -> GenreOut:
    genre = _genre_or_404(db, genre_id)
    if movies_repository.genre_name_taken(db, body.name, exclude_id=genre_id):
        raise _duplicate_genre()
    try:
        movies_repository.rename_genre(db, genre_id, body.name)
    except IntegrityError as exc:
        db.rollback()
        raise _duplicate_genre() from exc
    record_audit(
        db,
        actor_id=actor_id,
        action="genre.update",
        entity_type="genres",
        entity_id=genre_id,
        before=snapshot(genre),
        after={"id": genre_id, "name": body.name},
        ip=ip,
    )
    db.commit()
    return GenreOut(id=genre_id, name=body.name)


def delete_genre(db: Session, *, actor_id: int, genre_id: int, ip: str | None) -> None:
    """Xoá hẳn thể loại và gỡ khỏi mọi phim (thể loại không có lịch sử cần giữ)."""
    genre = _genre_or_404(db, genre_id)
    movies_repository.delete_genre(db, genre_id)
    record_audit(
        db,
        actor_id=actor_id,
        action="genre.delete",
        entity_type="genres",
        entity_id=genre_id,
        before=snapshot(genre),
        ip=ip,
    )
    db.commit()
