"""Envelope lỗi JSON thống nhất cho toàn API (SPEC mục 3.2).

Mọi lỗi trả về dạng `{"error": {"code", "message", "details"?}, "request_id"}`:
`code` để client rẽ nhánh, `message` tiếng Việt để hiển thị, `request_id` để tra log.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.common.schemas.response import UTF8JSONResponse
from app.middleware.request_id import get_request_id


logger = logging.getLogger(__name__)


class AppError(Exception):
    """Lỗi nghiệp vụ có chủ đích, service raise để trả về cho client."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: Mapping[str, Any] | list[Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.headers = dict(headers or {})


_HTTP_ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHENTICATED",
    403: "PERMISSION_DENIED",
    404: "RESOURCE_NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    503: "DEPENDENCY_UNAVAILABLE",
}

_HTTP_ERROR_MESSAGES = {
    401: "Vui lòng đăng nhập.",
    403: "Bạn không có quyền thực hiện thao tác này.",
    404: "Không tìm thấy tài nguyên.",
    405: "Phương thức không được hỗ trợ.",
}


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or get_request_id() or "unknown"


def error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: Mapping[str, Any] | list[Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> UTF8JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return UTF8JSONResponse(
        status_code=status_code,
        content={"error": error, "request_id": _request_id(request)},
        headers=dict(headers or {}),
    )


async def app_error_handler(request: Request, exc: AppError) -> UTF8JSONResponse:
    return error_response(
        request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        headers=exc.headers,
    )


async def http_error_handler(request: Request, exc: StarletteHTTPException) -> UTF8JSONResponse:
    # Lỗi do framework tự raise (404 sai đường dẫn, 405, thiếu header Bearer...).
    message = exc.detail if isinstance(exc.detail, str) else None
    if not message or message == "Not Found" or exc.status_code in _HTTP_ERROR_MESSAGES:
        message = _HTTP_ERROR_MESSAGES.get(exc.status_code, message or "Yêu cầu không hợp lệ.")
    return error_response(
        request,
        status_code=exc.status_code,
        code=_HTTP_ERROR_CODES.get(exc.status_code, "HTTP_ERROR"),
        message=message,
        headers=exc.headers,
    )


def _safe_context(ctx: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Giữ các ràng buộc như `min_length` để client dựng thông báo, bỏ object không phải JSON
    (ví dụ exception của validator tự viết)."""
    if not ctx:
        return None
    safe = {k: v for k, v in ctx.items() if isinstance(v, (str, int, float, bool))}
    return safe or None


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> UTF8JSONResponse:
    # Không trả `input` của Pydantic: nó có thể chứa mật khẩu hoặc token người dùng vừa gửi.
    details = []
    for error in exc.errors():
        item: dict[str, Any] = {
            "location": [str(part) for part in error.get("loc", ())],
            "message": error.get("msg", "Giá trị không hợp lệ"),
            "type": error.get("type", "value_error"),
        }
        context = _safe_context(error.get("ctx"))
        if context:
            item["context"] = context
        details.append(item)
    return error_response(
        request,
        status_code=422,
        code="VALIDATION_ERROR",
        message="Dữ liệu đầu vào không hợp lệ.",
        details=details,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> UTF8JSONResponse:
    logger.exception("Lỗi không xử lý được", extra={"request_id": _request_id(request)})
    return error_response(
        request,
        status_code=500,
        code="INTERNAL_SERVER_ERROR",
        message="Đã xảy ra lỗi hệ thống.",
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Đăng ký ở một chỗ để contract lỗi không lệch giữa các router."""
    app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, unhandled_error_handler)
