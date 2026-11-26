"""Truy vấn bảng `movies`, `genres`, `movie_genres`. Chủ sở hữu: module movies.
SQL tay + dataclass (ADR-003)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.utils import same_name
from app.common.utils.pagination import LIKE_ESCAPE, PageParams, contains_pattern


@dataclass(frozen=True)
class GenreRow:
    id: int
    name: str


@dataclass(frozen=True)
class MovieRow:
    id: int
    title: str
    description: str | None
    duration_minutes: int
    age_rating: str
    rating: Decimal | None
    language: str | None
    director: str | None
    release_date: date | None
    end_date: date | None
    poster_url: str | None
    trailer_url: str | None
    row_version: int
    created_at: datetime
    updated_at: datetime


_COLUMNS = """
    id, title, description, duration_minutes, age_rating, rating, language, director,
    release_date, end_date, poster_url, trailer_url, row_version, created_at, updated_at
"""
_UPDATABLE_COLUMNS = (
    "title",
    "description",
    "duration_minutes",
    "age_rating",
    "rating",
    "language",
    "director",
    "release_date",
    "end_date",
    "poster_url",
    "trailer_url",
)
_SORT_COLUMNS = {
    "title": "title",
    "release_date": "release_date",
    "rating": "rating",
    "created_at": "created_at",
}

# Điều kiện trạng thái theo ngày; `:today` là ngày hiện tại giờ Việt Nam (service truyền vào).
STATUS_CLAUSES = {
    "now_showing": (
        "release_date IS NOT NULL AND release_date <= :today "
        "AND (end_date IS NULL OR end_date >= :today)"
    ),
    "coming_soon": "(release_date IS NULL OR release_date > :today)",
    "ended": "(end_date IS NOT NULL AND end_date < :today)",
}


# ---- Phim ------------------------------------------------------------------------------


def get(db: Session, movie_id: int) -> MovieRow | None:
    """Phim chưa bị xoá mềm."""
    return sql.query_one(
        db,
        MovieRow,
        f"SELECT {_COLUMNS} FROM movies WHERE id = :id AND deleted_at IS NULL",
        id=movie_id,
    )


def get_many(db: Session, movie_ids: Sequence[int]) -> list[MovieRow]:
    """Gồm cả phim đã xoá mềm (suất chiếu, vé cũ vẫn cần tên phim)."""
    if not movie_ids:
        return []
    placeholders, params = sql.in_params("movie_id", movie_ids)
    return sql.query(
        db, MovieRow, f"SELECT {_COLUMNS} FROM movies WHERE id IN ({placeholders})", **params
    )


def list_page(
    db: Session,
    page_params: PageParams,
    *,
    today: date,
    sort: str,
    q: str | None = None,
    genre_id: int | None = None,
    age_rating: str | None = None,
    status: str | None = None,
) -> tuple[list[MovieRow], int]:
    clauses = ["deleted_at IS NULL"]
    params: dict[str, Any] = {}
    if q:
        clauses.append(
            f"(lower(title) LIKE :q {LIKE_ESCAPE} OR lower(director) LIKE :q {LIKE_ESCAPE})"
        )
        params["q"] = contains_pattern(q)
    if genre_id is not None:
        clauses.append(
            "EXISTS (SELECT 1 FROM movie_genres mg "
            "WHERE mg.movie_id = movies.id AND mg.genre_id = :genre_id)"
        )
        params["genre_id"] = genre_id
    if age_rating:
        clauses.append("age_rating = :age_rating")
        params["age_rating"] = age_rating
    if status:
        clauses.append(STATUS_CLAUSES[status])
        params["today"] = today
    where = sql.where(clauses)

    total = sql.scalar(db, f"SELECT COUNT(*) FROM movies {where}", **params)
    items = sql.query(
        db,
        MovieRow,
        f"""
        SELECT {_COLUMNS} FROM movies {where}
        {sql.order_by(sort, _SORT_COLUMNS, "id")}
        LIMIT :limit OFFSET :offset
        """,
        **params,
        limit=page_params.page_size,
        offset=page_params.offset,
    )
    return items, int(total or 0)


def create(db: Session, fields: dict[str, Any]) -> int:
    columns = [sql.identifier(name, _UPDATABLE_COLUMNS) for name in fields]
    values = ", ".join(f":{name}" for name in columns)
    return sql.insert(
        db,
        f"""
        INSERT INTO movies ({", ".join(columns)}, row_version)
        VALUES ({values}, 1)
        """,
        **fields,
    )


def update_fields(
    db: Session, movie_id: int, expected_row_version: int, fields: dict[str, Any]
) -> bool:
    return sql.update_versioned(
        db,
        table="movies",
        record_id=movie_id,
        expected_row_version=expected_row_version,
        fields=fields,
        allowed_columns=_UPDATABLE_COLUMNS,
    )


def soft_delete(db: Session, movie_id: int) -> bool:
    return (
        sql.execute(
            db,
            """
            UPDATE movies
            SET deleted_at = CURRENT_TIMESTAMP, row_version = row_version + 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :id AND deleted_at IS NULL
            """,
            id=movie_id,
        )
        == 1
    )


# ---- Liên kết phim - thể loại ----------------------------------------------------------


def genres_by_movie(db: Session, movie_ids: Sequence[int]) -> dict[int, list[GenreRow]]:
    """Thể loại của nhiều phim trong một truy vấn (tránh N+1 khi trả danh sách)."""
    result: dict[int, list[GenreRow]] = {movie_id: [] for movie_id in movie_ids}
    if not movie_ids:
        return result
    placeholders, params = sql.in_params("movie_id", movie_ids)
    rows = sql.query(
        db,
        _MovieGenreRow,
        f"""
        SELECT mg.movie_id, g.id, g.name
        FROM movie_genres mg JOIN genres g ON g.id = mg.genre_id
        WHERE mg.movie_id IN ({placeholders})
        ORDER BY g.name ASC, g.id ASC
        """,
        **params,
    )
    for row in rows:
        result[row.movie_id].append(GenreRow(id=row.id, name=row.name))
    return result


@dataclass(frozen=True)
class _MovieGenreRow:
    movie_id: int
    id: int
    name: str


def replace_genres(db: Session, movie_id: int, genre_ids: Sequence[int]) -> None:
    sql.execute(db, "DELETE FROM movie_genres WHERE movie_id = :movie_id", movie_id=movie_id)
    sql.execute_many(
        db,
        "INSERT INTO movie_genres (movie_id, genre_id) VALUES (:movie_id, :genre_id)",
        [{"movie_id": movie_id, "genre_id": genre_id} for genre_id in genre_ids],
    )


# ---- Thể loại --------------------------------------------------------------------------


def list_genres(db: Session) -> list[GenreRow]:
    return sql.query(db, GenreRow, "SELECT id, name FROM genres ORDER BY name ASC, id ASC")


def get_genre(db: Session, genre_id: int) -> GenreRow | None:
    return sql.query_one(db, GenreRow, "SELECT id, name FROM genres WHERE id = :id", id=genre_id)


def genre_name_taken(db: Session, name: str, *, exclude_id: int | None = None) -> bool:
    """Không phân biệt hoa thường (xem `same_name`); bảng thể loại nhỏ nên so trong Python."""
    return any(same_name(genre.name, name) for genre in list_genres(db) if genre.id != exclude_id)


def existing_genre_ids(db: Session, genre_ids: Sequence[int]) -> set[int]:
    if not genre_ids:
        return set()
    placeholders, params = sql.in_params("genre_id", genre_ids)
    return set(sql.column(db, f"SELECT id FROM genres WHERE id IN ({placeholders})", **params))


def create_genre(db: Session, name: str) -> int:
    return sql.insert(db, "INSERT INTO genres (name) VALUES (:name)", name=name)


def rename_genre(db: Session, genre_id: int, name: str) -> None:
    sql.execute(db, "UPDATE genres SET name = :name WHERE id = :id", id=genre_id, name=name)


def delete_genre(db: Session, genre_id: int) -> None:
    # SQLite trong test không bật khoá ngoại nên không dựa vào ON DELETE CASCADE.
    sql.execute(db, "DELETE FROM movie_genres WHERE genre_id = :id", id=genre_id)
    sql.execute(db, "DELETE FROM genres WHERE id = :id", id=genre_id)
