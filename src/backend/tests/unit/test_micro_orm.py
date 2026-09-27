"""Micro ORM `app/common/db.py` (ADR-003) trên SQLite in-memory, không cần app hay model."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.common import db as sql


@dataclass(frozen=True)
class ItemRow:
    id: int
    name: str
    active: bool
    price: Decimal
    meta: dict | None
    created_at: datetime
    row_version: int


@dataclass(frozen=True)
class NeedsMissingColumn:
    id: int
    not_selected: str


_COLUMNS = "id, name, active, price, meta, created_at, row_version"


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        db.execute(
            text(
                """
                CREATE TABLE items (
                    id INTEGER PRIMARY KEY,
                    name VARCHAR(50) NOT NULL,
                    active BOOLEAN NOT NULL,
                    price NUMERIC(12, 2) NOT NULL,
                    meta JSON,
                    row_version INTEGER NOT NULL DEFAULT 1,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        for name, active, price in [("b", 1, "20.50"), ("a", 0, "10"), ("c", 1, "5")]:
            sql.execute(
                db,
                "INSERT INTO items (name, active, price, meta) VALUES (:n, :a, :p, :m)",
                n=name,
                a=active,
                p=price,
                m='{"tag": "x"}',
            )
        yield db
    engine.dispose()


def test_query_maps_rows_and_coerces_driver_types(session):
    rows = sql.query(session, ItemRow, f"SELECT {_COLUMNS} FROM items ORDER BY id")
    assert [r.name for r in rows] == ["b", "a", "c"]
    first = rows[0]
    # SQLite trả int/str; micro ORM ép theo kiểu khai báo của dataclass.
    assert first.active is True and rows[1].active is False
    assert first.price == Decimal("20.5")
    assert first.meta == {"tag": "x"}
    assert isinstance(first.created_at, datetime) and first.created_at.tzinfo == UTC


def test_query_one_returns_none_when_no_row(session):
    found = sql.query_one(session, ItemRow, f"SELECT {_COLUMNS} FROM items WHERE name = :n", n="a")
    assert found is not None and found.name == "a"
    missing = sql.query_one(session, ItemRow, f"SELECT {_COLUMNS} FROM items WHERE id = :i", i=99)
    assert missing is None


def test_select_missing_a_dataclass_field_fails_loudly(session):
    with pytest.raises(KeyError):
        sql.query(session, NeedsMissingColumn, "SELECT id FROM items")


def test_bind_parameters_are_not_interpolated(session):
    hostile = "a' OR '1'='1"
    rows = sql.query(session, ItemRow, f"SELECT {_COLUMNS} FROM items WHERE name = :n", n=hostile)
    assert rows == []


def test_scalar_column_and_execute(session):
    assert sql.scalar(session, "SELECT COUNT(*) FROM items") == 3
    assert sql.column(session, "SELECT name FROM items ORDER BY name") == ["a", "b", "c"]
    assert sql.execute(session, "UPDATE items SET active = :a", a=True) == 3


def test_update_versioned_checks_and_bumps_row_version(session):
    ok = sql.update_versioned(
        session,
        table="items",
        record_id=1,
        expected_row_version=1,
        fields={"name": "b2"},
        allowed_columns=("name",),
    )
    assert ok is True
    row = sql.query_one(session, ItemRow, f"SELECT {_COLUMNS} FROM items WHERE id = 1")
    assert row is not None and row.name == "b2" and row.row_version == 2

    stale = sql.update_versioned(
        session,
        table="items",
        record_id=1,
        expected_row_version=1,
        fields={"name": "lost update"},
        allowed_columns=("name",),
    )
    assert stale is False


def test_dynamic_identifiers_must_be_allowlisted(session):
    with pytest.raises(ValueError):
        sql.update_versioned(
            session,
            table="items",
            record_id=1,
            expected_row_version=1,
            fields={"price": 0},
            allowed_columns=("name",),
        )
    with pytest.raises(ValueError):
        sql.identifier("name; DROP TABLE items", ("name; DROP TABLE items",))


def test_order_by_and_where_helpers():
    columns = {"name": "name", "created_at": "created_at"}
    assert sql.order_by("-created_at", columns, "id") == "ORDER BY created_at DESC, id ASC"
    assert sql.order_by("name", columns, "id") == "ORDER BY name ASC, id ASC"
    with pytest.raises(KeyError):
        sql.order_by("password_hash", columns, "id")
    assert sql.where([]) == ""
    assert sql.where(["a = :a", "b = :b"]) == "WHERE a = :a AND b = :b"
