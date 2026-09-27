"""Log truy cập HTTP có cấu trúc, không chứa body.

Đây là truy vết mức vận hành (ai gọi route nào, mã trả về, mất bao lâu). Audit nghiệp vụ
(ai đổi dữ liệu gì) vẫn do service ghi vào bảng `audit_logs` trong cùng transaction.
"""

from __future__ import annotations

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send


logger = logging.getLogger("app.audit")


def _clean(value: str, max_length: int) -> str:
    return value.replace("\r", " ").replace("\n", " ")[:max_length]


def _route_template(scope: Scope) -> str:
    """Mẫu route đầy đủ (`/api/v1/users/{user_id}`) thay vì đường dẫn thật, để không log định
    danh nằm trong URL. `route.path_format` chỉ tương đối với router con (không có prefix
    `/api/v1`), nên ghép lại phần prefix lấy từ đường dẫn thật."""
    path = str(scope.get("path", ""))
    template = getattr(scope.get("route"), "path_format", None)
    if not template:
        return path
    try:
        concrete = template.format(**scope.get("path_params", {}))
    except (KeyError, IndexError, ValueError):
        return template
    return path[: -len(concrete)] + template if path.endswith(concrete) else template


class AuditMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status_code = 500

        async def capture_status(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture_status)
        finally:
            state = scope.get("state", {})
            path = _route_template(scope)
            client = scope.get("client")
            user = state.get("user")
            logger.info(
                "%s %s %s",
                scope.get("method"),
                _clean(str(path), 300),
                status_code,
                extra={
                    "audit_event": "http_request",
                    "request_id": state.get("request_id"),
                    "status_code": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    "client_ip": client[0] if client else None,
                    "actor_id": getattr(user, "id", None),
                },
            )
