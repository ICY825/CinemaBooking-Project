"""HTTP↔schema mapping cho combo. Danh sách combo đang bán là công khai; quản trị cần
quyền `catalog.manage`."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import client_ip, require_permission
from app.modules.concessions import service as combos_service
from app.modules.concessions.schemas import ComboCreate, ComboOut, ComboUpdate
from app.modules.users.repository import UserRow


router = APIRouter(prefix="/combos", tags=["concessions"])

_catalog_admin = require_permission(PermissionCode.CATALOG_MANAGE)


@router.get("", response_model=list[ComboOut])
def list_combos(db: Session = Depends(get_db)) -> list[ComboOut]:
    """Combo đang bán."""
    return combos_service.list_combos(db, include_inactive=False)


@router.get("/all", response_model=list[ComboOut], dependencies=[Depends(_catalog_admin)])
def list_all_combos(db: Session = Depends(get_db)) -> list[ComboOut]:
    """Gồm cả combo đã ngừng bán (admin)."""
    return combos_service.list_combos(db, include_inactive=True)


@router.post("", response_model=ComboOut, status_code=status.HTTP_201_CREATED)
def create_combo(
    body: ComboCreate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> ComboOut:
    return combos_service.create_combo(db, actor_id=actor.id, body=body, ip=client_ip(request))


@router.patch("/{combo_id}", response_model=ComboOut)
def update_combo(
    combo_id: int,
    body: ComboUpdate,
    request: Request,
    actor: UserRow = Depends(_catalog_admin),
    db: Session = Depends(get_db),
) -> ComboOut:
    return combos_service.update_combo(
        db, actor_id=actor.id, combo_id=combo_id, body=body, ip=client_ip(request)
    )
