"""Truy vấn bảng `audit_logs`. Chủ sở hữu: module audit_logs. SQL tay (ADR-003).

Chỉ ghi thêm và đọc; không có hàm sửa/xoá.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.common import db as sql
from app.common.utils.pagination import PageParams


@dataclass(frozen=True)
class AuditLogRow:
    id: int
    actor_id: int | None
    action: str
    entity_type: str
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    ip: str | None
    request_id: str | None
    created_at: datetime


# `before` là từ khoá của MySQL nên phải bọc backtick (SQLite cũng chấp nhận).
_COLUMNS = (
    "id, actor_id, action, entity_type, entity_id, `before`, `after`, ip, request_id, created_at"
)


def _json(value: dict[str, Any] | None) -> str | None:
    # Cột JSON nhận chuỗi JSON qua tham số bind; `default=str` cho datetime/Decimal.
    return json.dumps(value, ensure_ascii=False, default=str) if value is not None else None


def insert(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: str | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    ip: str | None,
    request_id: str | None,
) -> None:
    sql.execute(
        db,
        """
        INSERT INTO audit_logs
            (actor_id, action, entity_type, entity_id, `before`, `after`, ip, request_id)
        VALUES
            (:actor_id, :action, :entity_type, :entity_id, :before, :after, :ip, :request_id)
        """,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=_json(before),
        after=_json(after),
        ip=ip,
        request_id=request_id,
    )


def list_page(
    db: Session,
    page_params: PageParams,
    *,
    actor_id: int | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
) -> tuple[list[AuditLogRow], int]:
    filters = {
        "actor_id": actor_id,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
    }
    params = {name: value for name, value in filters.items() if value is not None}
    where = sql.where([f"{name} = :{name}" for name in params])

    total = sql.scalar(db, f"SELECT COUNT(*) FROM audit_logs {where}", **params)
    items = sql.query(
        db,
        AuditLogRow,
        f"""
        SELECT {_COLUMNS} FROM audit_logs {where}
        ORDER BY created_at DESC, id DESC
        LIMIT :limit OFFSET :offset
        """,
        **params,
        limit=page_params.page_size,
        offset=page_params.offset,
    )
    return items, int(total or 0)
