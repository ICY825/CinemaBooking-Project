"""HTTP↔schema mapping cho phim và thể loại. Đọc công khai; ghi cần quyền `catalog.manage`."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.common.enums import AgeRating
from app.common.schemas.pagination import Page
from app.common.utils.pagination import PageParams, page_params
from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import client_ip, require_permission
from app.modules.movies import service as movies_service
from app.modules.movies.schemas import (
    GenreIn,
    GenreOut,
    MovieCreate,
    MovieOut,
    MovieSort,
    MovieStatus,
    MovieUpdate,
)
from app.modules.users.repository import UserRow


router = APIRouter(prefix="/movies", tags=["movies"])
genres_router = APIRouter(prefix="/genres", tags=["movies"])

_catalog_admin = require_permission(PermissionCode.CATALOG_MANAGE)


# ---- Phim ------------------------------------------------------------------------------


@router.get("", response_model=Page[MovieOut])
def list_movies(
    q: str | None = Query(default=None, max_length=100, description="Tìm theo tên phim, đạo diễn"),
    genre_id: int | None = None,
    age_rating: AgeRating | None = None,
    status: MovieStatus | None = Query(
        default=None, description="now_showing | coming_soon | ended (theo ngày giờ Việt Nam)"
    ),
    sort: MovieSort = "-release_date",
    pagination: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
) -> Page[MovieOut]:
    return movies_service.list_movies(
        db,
        page_params=pagination,
        q=q,
        genre_id=genre_id,
        age_rating=age_rating,
        status=status,
        sort=sort,
    )


@router.get("/{movie_id}", response_model=MovieOut)
def get_movie(movie_id: int, db: Session = Depends(get_db)) -> MovieOut:
    return movies_service.get_movie(db, movie_id)


@router.post("", response_model=MovieOut, status_code=status.HTTP_201_CREATED)
def create_movie(
    body: MovieCreate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> MovieOut:
    return movies_service.create_movie(db, actor_id=actor.id, body=body, ip=client_ip(request))


@router.patch("/{movie_id}", response_model=MovieOut)
def update_movie(
    movie_id: int,
    body: MovieUpdate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> MovieOut:
    return movies_service.update_movie(
        db, actor_id=actor.id, movie_id=movie_id, body=body, ip=client_ip(request)
    )


@router.delete("/{movie_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_movie(
    movie_id: int,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> None:
    movies_service.delete_movie(db, actor_id=actor.id, movie_id=movie_id, ip=client_ip(request))


# ---- Thể loại --------------------------------------------------------------------------


@genres_router.get("", response_model=list[GenreOut])
def list_genres(db: Session = Depends(get_db)) -> list[GenreOut]:
    return movies_service.list_genres(db)


@genres_router.post("", response_model=GenreOut, status_code=status.HTTP_201_CREATED)
def create_genre(
    body: GenreIn,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> GenreOut:
    return movies_service.create_genre(db, actor_id=actor.id, body=body, ip=client_ip(request))


@genres_router.patch("/{genre_id}", response_model=GenreOut)
def rename_genre(
    genre_id: int,
    body: GenreIn,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> GenreOut:
    return movies_service.rename_genre(
        db, actor_id=actor.id, genre_id=genre_id, body=body, ip=client_ip(request)
    )


@genres_router.delete("/{genre_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_genre(
    genre_id: int,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> None:
    movies_service.delete_genre(db, actor_id=actor.id, genre_id=genre_id, ip=client_ip(request))
