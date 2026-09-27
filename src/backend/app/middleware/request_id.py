"""Gắn mã tương quan `X-Request-ID` cho mỗi request.

Mã được giữ ở cả `request.state` và một context variable: handler dùng cái trước, còn
code không có `Request` (log formatter, `record_audit`) dùng cái sau. Nginx đã sinh sẵn mã
nếu client không gửi, nên log của Nginx và của API trùng nhau.
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar, Token

from starlette.types import ASGIApp, Message, Receive, Scope, Send


REQUEST_ID_HEADER = b"x-request-id"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")

request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    return request_id_context.get()


def _new_request_id() -> str:
    return f"req-{uuid.uuid4().hex}"


def _request_id_from_headers(scope: Scope) -> str:
    for name, value in scope.get("headers", []):
        if name.lower() != REQUEST_ID_HEADER:
            continue
        try:
            candidate = value.decode("ascii")
        except UnicodeDecodeError:
            break
        if _SAFE_REQUEST_ID.fullmatch(candidate):
            return candidate
        break
    return _new_request_id()


class RequestIDMiddleware:
    """Giữ mã client gửi nếu chỉ gồm ký tự an toàn cho log (≤ 64 ký tự, vừa cột
    `audit_logs.request_id`); giá trị khác bị thay bằng mã mới chứ không làm request lỗi."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _request_id_from_headers(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        token: Token[str | None] = request_id_context.set(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != REQUEST_ID_HEADER
                ]
                headers.append((REQUEST_ID_HEADER, request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_id_context.reset(token)
