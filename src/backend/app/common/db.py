"""Truy cập dữ liệu kiểu micro ORM (giống Dapper): SQL viết tay + map sang dataclass (ADR-003).

Repository của mọi module viết SQL trực tiếp, chỉ dùng tham số bind `:ten`, và nhận về
dataclass bất biến thay vì object ORM. Engine, `Session` và transaction vẫn của SQLAlchemy,
nên service commit/rollback như cũ; model ORM chỉ còn là định nghĩa schema cho Alembic,
seed và test factory.

Quy ước:

- Không nối giá trị người dùng vào SQL. Chỉ tên bảng/cột lấy từ hằng trong code (allowlist)
  mới được đưa vào chuỗi SQL, ví dụ ORDER BY hoặc SET động (`identifier`, `order_by`).
- Chỉ dùng SQL chạy được trên cả MySQL 8 (DB thật) và SQLite (test nhanh không cần server):
  - `CURRENT_TIMESTAMP` thay cho `now()`/`UTC_TIMESTAMP()`; phiên MySQL đã ép về UTC
    (`app/core/database.py`).
  - Không có `RETURNING` (MySQL 8 không hỗ trợ): INSERT đi qua `insert()` lấy id vừa sinh rồi
    đọc lại bằng SELECT.
  - Không có `ON CONFLICT`/`ON DUPLICATE KEY`: kiểm trùng trước, bắt `IntegrityError` cho
    trường hợp đua.
  - LIKE dùng `ESCAPE '!'` (xem `escape_like`); `'\\'` là ký tự escape chuỗi của MySQL nên
    `ESCAPE '\\'` không viết được giống nhau trên hai DB.
  - Tên cột trùng từ khoá của MySQL (`before`, `rank`...) bọc trong dấu backtick; SQLite
    cũng hiểu cú pháp này. Không dùng dấu nháy kép cho tên (MySQL coi là chuỗi).
  - Không dùng `::type` (dấu `:` xung đột với tham số của `text()`); dùng `CAST(x AS type)`.
- `updated_at` không được ORM tự cập nhật ở đây: mọi UPDATE phải tự đặt
  `updated_at = CURRENT_TIMESTAMP` (hàm `update_versioned` đã làm).
- INSERT phải ghi rõ các cột có default phía Python (`row_version`, `is_active`...): default
  của ORM không chạy khi dùng SQL tay.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import re
import types
import typing
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import cache
from typing import Any, TypeVar, cast

from sqlalchemy import RowMapping, text
from sqlalchemy.orm import Session


T = TypeVar("T")

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


def _to_datetime(value: Any) -> Any:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    # SQLite không lưu múi giờ; mọi mốc thời gian trong DB là UTC.
    if isinstance(value, datetime) and value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value


def _to_json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _to_time(value: Any) -> Any:
    if isinstance(value, str):
        return time.fromisoformat(value)
    if isinstance(value, timedelta):  # PyMySQL trả cột TIME dưới dạng timedelta
        return (datetime.min + value).time()
    return value


# Driver SQLite trả int cho bool, chuỗi cho datetime/date/JSON; PyMySQL trả int (TINYINT) cho
# bool, chuỗi cho JSON và datetime không có múi giờ.
# Ép theo kiểu khai báo của dataclass để repository không phụ thuộc driver.
_CONVERTERS: dict[Any, Callable[[Any], Any]] = {
    bool: lambda v: bool(v) if isinstance(v, int) else v,
    int: int,  # SUM()/COUNT() của MySQL có thể trả Decimal
    datetime: _to_datetime,
    date: lambda v: date.fromisoformat(v) if isinstance(v, str) else v,
    time: _to_time,
    Decimal: lambda v: v if isinstance(v, Decimal) else Decimal(str(v)),
    dict: _to_json,
    list: _to_json,
}


def _converter_for(annotation: Any) -> Callable[[Any], Any] | None:
    if isinstance(annotation, types.UnionType) or typing.get_origin(annotation) is typing.Union:
        # `X | None`: dùng converter của X.
        candidates = [a for a in typing.get_args(annotation) if a is not type(None)]
        return _converter_for(candidates[0]) if len(candidates) == 1 else None
    return _CONVERTERS.get(typing.get_origin(annotation) or annotation)


@cache
def _field_converters(row_type: type) -> dict[str, Callable[[Any], Any] | None]:
    hints = typing.get_type_hints(row_type)
    return {field.name: _converter_for(hints[field.name]) for field in dataclasses.fields(row_type)}


def _to_row(row_type: type[T], mapping: RowMapping) -> T:
    """Map theo tên cột như Dapper, nhưng chặt hơn: thiếu cột cho một field là lỗi (bắt
    SELECT viết sót cột ngay khi chạy test thay vì trả dữ liệu thiếu)."""
    values = {}
    # `type[T]` với T tự do không được mypy coi là Hashable; lớp dataclass thì luôn hash được.
    for name, convert in _field_converters(cast(type, row_type)).items():
        value = mapping[name]
        values[name] = convert(value) if convert is not None and value is not None else value
    return row_type(**values)


# Cùng định dạng SQLAlchemy dùng khi ORM ghi vào SQLite (luôn có phần micro giây), để so sánh
# chuỗi trên SQLite đúng cả khi hai mốc bằng nhau; MySQL tự ép chuỗi này về DATETIME/TIME.
_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S.%f"
_TIME_FORMAT = "%H:%M:%S.%f"


def _bind_value(value: Any) -> Any:
    """Chuẩn hoá giá trị tham số để hai driver nhận giống nhau.

    - datetime -> chuỗi UTC không kèm múi giờ (`_DATETIME_FORMAT`): DB lưu UTC dạng naive.
      Datetime không có múi giờ được coi là đã ở UTC.
    - date -> `YYYY-MM-DD`, time -> `HH:MM:SS.ffffff` (sqlite3 không bind được `time`).
    - Decimal -> chuỗi: sqlite3 không bind được Decimal; MySQL tự ép chuỗi số về DECIMAL.
    - Enum -> `.value`.
    """
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        return value.strftime(_DATETIME_FORMAT)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.strftime(_TIME_FORMAT)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, enum.Enum):
        return value.value
    return value


def _bind(params: Mapping[str, Any]) -> dict[str, Any]:
    return {name: _bind_value(value) for name, value in params.items()}


def query(db: Session, row_type: type[T], sql: str, **params: Any) -> list[T]:
    result = db.execute(text(sql), _bind(params))
    return [_to_row(row_type, row) for row in result.mappings()]


def query_one(db: Session, row_type: type[T], sql: str, **params: Any) -> T | None:
    row = db.execute(text(sql), _bind(params)).mappings().first()
    return _to_row(row_type, row) if row is not None else None


def scalar(db: Session, sql: str, **params: Any) -> Any:
    return db.scalar(text(sql), _bind(params))


def column(db: Session, sql: str, **params: Any) -> list[Any]:
    """Giá trị cột đầu tiên của mọi dòng, ví dụ danh sách id."""
    return list(db.scalars(text(sql), _bind(params)))


def execute(db: Session, sql: str, **params: Any) -> int:
    """Chạy INSERT/UPDATE/DELETE, trả số dòng bị ảnh hưởng.

    MySQL đếm dòng *thực sự đổi giá trị*, không phải dòng khớp WHERE: UPDATE ghi lại đúng giá
    trị cũ trả 0. Câu UPDATE cần biết "có khớp không" phải luôn đổi ít nhất một cột (ví dụ
    `row_version = row_version + 1` như `update_versioned`).
    """
    result = db.execute(text(sql), _bind(params))
    return int(result.rowcount)  # type: ignore[attr-defined]


def insert(db: Session, sql: str, **params: Any) -> int:
    """Chạy một câu INSERT một dòng, trả id tự tăng vừa sinh (thay cho `RETURNING id`)."""
    result = db.execute(text(sql), _bind(params))
    new_id = result.lastrowid  # type: ignore[attr-defined]
    if not new_id:
        raise RuntimeError("INSERT không sinh id tự tăng")
    return int(new_id)


def execute_many(db: Session, sql: str, rows: Sequence[Mapping[str, Any]]) -> int:
    """Chạy cùng một câu INSERT/UPDATE cho nhiều bộ tham số (executemany), trả số bộ."""
    if not rows:
        return 0
    db.execute(text(sql), [_bind(row) for row in rows])
    return len(rows)


def in_params(name: str, values: Sequence[Any]) -> tuple[str, dict[str, Any]]:
    """Dựng `IN (...)` với một tham số bind cho mỗi giá trị, chạy được trên mọi driver:

        placeholders, params = in_params("id", [3, 5])
        # placeholders == ":id_0, :id_1"; dùng: f"WHERE id IN ({placeholders})"

    `values` rỗng thì trả `NULL` (IN (NULL) không khớp dòng nào) để câu SQL vẫn hợp lệ.
    """
    if not values:
        return "NULL", {}
    params = {f"{name}_{i}": value for i, value in enumerate(values)}
    return ", ".join(f":{key}" for key in params), params


def identifier(name: str, allowed: Sequence[str]) -> str:
    """Tên cột/bảng động phải nằm trong allowlist của repository."""
    if name not in allowed or not _IDENTIFIER.match(name):
        raise ValueError(f"Tên cột không hợp lệ: {name!r}")
    return name


def update_versioned(
    db: Session,
    *,
    table: str,
    record_id: Any,
    expected_row_version: int,
    fields: Mapping[str, Any],
    allowed_columns: Sequence[str],
    increments: Sequence[str] = (),
) -> bool:
    """UPDATE có điều kiện `row_version` (khoá lạc quan, PRD BR6) bằng SQL tay.

    `increments` là các cột tăng 1 ngay trong SQL (ví dụ `token_version` khi khoá tài khoản)
    để không phải đọc giá trị cũ rồi ghi lại. Trả `True` nếu đúng 1 dòng được cập nhật;
    `False` nghĩa là bản ghi không tồn tại hoặc `row_version` đã cũ.
    """
    table_name = identifier(table, (table,))
    assignments = [f"{identifier(name, allowed_columns)} = :{name}" for name in fields]
    assignments += [f"{identifier(name, allowed_columns)} = {name} + 1" for name in increments]
    assignments += ["row_version = row_version + 1", "updated_at = CURRENT_TIMESTAMP"]
    sql = (
        f"UPDATE {table_name} SET {', '.join(assignments)} "
        "WHERE id = :_id AND row_version = :_expected_row_version"
    )
    params = {**fields, "_id": record_id, "_expected_row_version": expected_row_version}
    return execute(db, sql, **params) == 1


def order_by(sort: str, columns: Mapping[str, str], tiebreaker: str) -> str:
    """Biến `sort` (đã qua allowlist `Literal[...]` ở router, ví dụ `-created_at`) thành mệnh
    đề ORDER BY; luôn thêm khoá phụ để phân trang ổn định."""
    column_name = columns[sort.lstrip("-")]
    direction = "DESC" if sort.startswith("-") else "ASC"
    return f"ORDER BY {column_name} {direction}, {tiebreaker} ASC"


def where(clauses: Sequence[str]) -> str:
    return f"WHERE {' AND '.join(clauses)}" if clauses else ""
