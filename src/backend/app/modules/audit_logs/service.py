"""Ghi và tra cứu audit log (PRD F1.6).

`record_audit` không commit: nó luôn chạy bên trong transaction nghiệp vụ của caller, nên ghi
audit lỗi thì thay đổi nghiệp vụ cũng bị rollback (không có thay đổi nào thiếu dấu vết).
"""

from __future__ import annotations

import dataclasses
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.common.schemas.pagination import Page
from app.common.utils.pagination import PageParams
from app.core.logging import redact
from app.middleware.request_id import get_request_id
from app.modules.audit_logs import repository as audit_logs_repository
from app.modules.audit_logs.schemas import AuditLogView


# Không bao giờ chép vào before/after, kể cả dạng đã che.
_SECRET_FIELDS = frozenset({"password_hash", "token_version"})


def snapshot(row: Any) -> dict[str, Any]:
    """Dict JSON-safe của một dataclass Row, bỏ các trường bí mật."""
    data = {k: v for k, v in dataclasses.asdict(row).items() if k not in _SECRET_FIELDS}
    return jsonable_encoder(data)


def record_audit(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | str | None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    audit_logs_repository.insert(
        db,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        before=redact(before),
        after=redact(after),
        ip=ip,
        request_id=get_request_id(),
    )


def list_audit_logs(
    db: Session,
    *,
    page_params: PageParams,
    actor_id: int | None,
    action: str | None,
    entity_type: str | None,
    entity_id: str | None,
) -> Page[AuditLogView]:
    items, total = audit_logs_repository.list_page(
        db,
        page_params,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
    )
    return Page(
        items=[AuditLogView.model_validate(item, from_attributes=True) for item in items],
        page=page_params.page,
        page_size=page_params.page_size,
        total=total,
    )
