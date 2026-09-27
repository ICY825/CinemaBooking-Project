"""HTTP↔schema mapping cho tra cứu audit log. Chỉ admin, chỉ đọc (task 6.4, UC-21)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.schemas.pagination import Page
from app.common.utils.pagination import PageParams, page_params
from app.core.constants import PermissionCode
from app.core.database import get_db
from app.dependencies import require_permission
from app.modules.audit_logs import service as audit_logs_service
from app.modules.audit_logs.schemas import AuditLogView


router = APIRouter(
    prefix="/audit-logs",
    tags=["audit-logs"],
    dependencies=[Depends(require_permission(PermissionCode.AUDIT_READ))],
)


@router.get("", response_model=Page[AuditLogView])
def list_audit_logs(
    actor_id: int | None = Query(default=None),
    action: str | None = Query(default=None, max_length=60),
    entity_type: str | None = Query(default=None, max_length=60),
    entity_id: str | None = Query(default=None, max_length=60),
    pagination: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
) -> Page[AuditLogView]:
    return audit_logs_service.list_audit_logs(
        db,
        page_params=pagination,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
    )
