"""HTTP↔schema mapping cho rạp. Công khai, không cần đăng nhập."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.cinemas import service as cinemas_service
from app.modules.cinemas.schemas import CinemaOut


router = APIRouter(prefix="/cinemas", tags=["cinemas"])


@router.get("", response_model=list[CinemaOut])
def list_cinemas(
    city: str | None = Query(default=None, max_length=60),
    db: Session = Depends(get_db),
) -> list[CinemaOut]:
    return cinemas_service.list_cinemas(db, city=city)
