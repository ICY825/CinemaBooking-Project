"""HTTP↔schema mapping cho mã giảm giá. Khách đã đăng nhập xem trước được mức giảm; quản trị
cần quyền `promotion.manage`."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import client_ip, get_current_user, require_permission
from app.modules.promotions import service as vouchers_service
from app.modules.promotions.schemas import (
    VoucherCheck,
    VoucherCheckOut,
    VoucherCreate,
    VoucherOut,
    VoucherUpdate,
)
from app.modules.users.repository import UserRow


router = APIRouter(prefix="/vouchers", tags=["promotions"])

_manager = require_permission(PermissionCode.PROMOTION_MANAGE)


@router.post("/check", response_model=VoucherCheckOut, dependencies=[Depends(get_current_user)])
def check_voucher(body: VoucherCheck, db: Session = Depends(get_db)) -> VoucherCheckOut:
    """Xem trước mức giảm cho một tạm tính. Không giữ lượt dùng."""
    return vouchers_service.check_voucher(db, code=body.code, subtotal=body.subtotal)


@router.get("", response_model=list[VoucherOut], dependencies=[Depends(_manager)])
def list_vouchers(db: Session = Depends(get_db)) -> list[VoucherOut]:
    return vouchers_service.list_vouchers(db)


@router.post("", response_model=VoucherOut, status_code=status.HTTP_201_CREATED)
def create_voucher(
    body: VoucherCreate,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> VoucherOut:
    return vouchers_service.create_voucher(db, actor_id=actor.id, body=body, ip=client_ip(request))


@router.patch("/{voucher_id}", response_model=VoucherOut)
def update_voucher(
    voucher_id: int,
    body: VoucherUpdate,
    request: Request,
    actor: UserRow = Depends(_manager),
    db: Session = Depends(get_db),
) -> VoucherOut:
    return vouchers_service.update_voucher(
        db, actor_id=actor.id, voucher_id=voucher_id, body=body, ip=client_ip(request)
    )
