"""Use case combo bắp nước (PRD F5.3, task 4.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.utils import expect, same_name
from app.core.exceptions import (
    duplicate_resource,
    resource_not_found,
    validation_error,
    version_conflict,
)
from app.modules.audit_logs.service import record_audit, snapshot
from app.modules.concessions import repository as combos_repository
from app.modules.concessions.repository import ComboRow
from app.modules.concessions.schemas import ComboCreate, ComboOut, ComboUpdate


def _view(row: ComboRow) -> ComboOut:
    return ComboOut.model_validate(row, from_attributes=True)


def _duplicate() -> Exception:
    return duplicate_resource("name", "Tên combo đã tồn tại.")


def _name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    return any(same_name(n, name) for n in combos_repository.names(db, exclude_id=exclude_id))


# ---- Dùng bởi module bookings ----------------------------------------------------------


@dataclass(frozen=True)
class ComboLine:
    combo_id: int
    name: str
    quantity: int
    unit_price: Decimal

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity


def price_lines(db: Session, items: Sequence[tuple[int, int]]) -> list[ComboLine]:
    """`items` = [(combo_id, quantity)]. Combo phải đang bán; giá lấy theo giá hiện hành."""
    if not items:
        return []
    combos = {c.id: c for c in combos_repository.get_many(db, [cid for cid, _ in items])}
    missing = [cid for cid, _ in items if cid not in combos or not combos[cid].is_active]
    if missing:
        raise validation_error(
            "Combo không tồn tại hoặc đã ngừng bán.",
            [
                {
                    "location": ["body", "combos"],
                    "message": f"Combo không bán: {missing}",
                    "type": "not_found",
                }
            ],
        )
    return [
        ComboLine(combo_id=cid, name=combos[cid].name, quantity=qty, unit_price=combos[cid].price)
        for cid, qty in items
    ]


def names_by_id(db: Session, combo_ids: Sequence[int]) -> dict[int, str]:
    return {c.id: c.name for c in combos_repository.get_many(db, list(set(combo_ids)))}


# ---- Đọc / quản trị --------------------------------------------------------------------


def list_combos(db: Session, *, include_inactive: bool) -> list[ComboOut]:
    return [_view(c) for c in combos_repository.list_combos(db, active_only=not include_inactive)]


def create_combo(db: Session, *, actor_id: int, body: ComboCreate, ip: str | None) -> ComboOut:
    if _name_taken(db, body.name):
        raise _duplicate()
    try:
        combo_id = combos_repository.create(db, body.model_dump())
    except IntegrityError as exc:
        db.rollback()
        raise _duplicate() from exc
    combo = expect(combos_repository.get(db, combo_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="combo.create",
        entity_type="combos",
        entity_id=combo_id,
        after=snapshot(combo),
        ip=ip,
    )
    db.commit()
    return _view(combo)


def update_combo(
    db: Session, *, actor_id: int, combo_id: int, body: ComboUpdate, ip: str | None
) -> ComboOut:
    before = combos_repository.get(db, combo_id)
    if before is None:
        raise resource_not_found("Combo")
    changes = {
        k: v
        for k, v in body.model_dump(exclude_unset=True, exclude={"row_version"}).items()
        if v is not None or k == "description"
    }
    if "name" in changes and _name_taken(db, changes["name"], exclude_id=combo_id):
        raise _duplicate()
    try:
        ok = combos_repository.update_fields(db, combo_id, body.row_version, changes)
    except IntegrityError as exc:
        db.rollback()
        raise _duplicate() from exc
    if not ok:
        db.rollback()
        raise version_conflict()
    combo = expect(combos_repository.get(db, combo_id))
    record_audit(
        db,
        actor_id=actor_id,
        action="combo.update",
        entity_type="combos",
        entity_id=combo_id,
        before=snapshot(before),
        after=snapshot(combo),
        ip=ip,
    )
    db.commit()
    return _view(combo)
