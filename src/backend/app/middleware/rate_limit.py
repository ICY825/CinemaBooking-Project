"""Rate limit HTTP theo cửa sổ cố định trên Redis (PRD NFR3).

Khoá đếm theo IP client (đã băm, không lưu IP thô vào Redis). IP chỉ đáng tin khi Uvicorn
nhận `X-Forwarded-For` từ đúng Nginx (`FORWARDED_ALLOW_IPS` trong compose), nên gọi thẳng
cổng API cũng không giả IP để né giới hạn được.

Redis lỗi: route nhạy cảm (đăng nhập, quên mật khẩu) trả 503 thay vì bỏ giới hạn; route
thường vẫn chạy.

Giới hạn `per_user` (API giữ ghế, PRD NFR3: 10 lần/phút/người) đếm theo `sub` của access token
(chỉ kiểm chữ ký, không truy cập DB); thiếu hoặc sai token thì đếm theo IP như thường. Ngoài ra
số đơn đang giữ ghế của một người còn bị giới hạn trong DB (`MAX_PENDING_RESERVATIONS_PER_USER`),
nên Redis sập vẫn không giữ ghế tràn lan.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.asyncio import from_url as redis_from_url
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.security import TokenError, decode_token


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RateLimit:
    requests: int
    window_seconds: int
    per_user: bool = False  # đếm theo người dùng đăng nhập thay vì theo IP

    def __post_init__(self) -> None:
        if self.requests < 1 or self.window_seconds < 1:
            raise ValueError("Giới hạn phải là số dương")


DEFAULT_RATE_LIMIT = RateLimit(120, 60)
DEFAULT_ROUTE_LIMITS: dict[tuple[str, str], RateLimit] = {
    ("POST", "/api/v1/auth/login"): RateLimit(10, 60),
    ("POST", "/api/v1/auth/forgot-password"): RateLimit(5, 900),
    ("POST", "/api/v1/reservations"): RateLimit(10, 60, per_user=True),
}


def _identity(scope: Scope, limit: RateLimit) -> str:
    if limit.per_user:
        for name, value in scope.get("headers", []):
            if name == b"authorization" and value[:7].lower() == b"bearer ":
                try:
                    return f"user:{decode_token(value[7:].decode(), 'access').sub}"
                except TokenError:
                    break  # token hết hạn/sai: endpoint sẽ trả 401, vẫn đếm theo IP
    client = scope.get("client")
    return f"ip:{client[0] if client else 'unknown'}"


class RateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        redis_url: str | None = None,
        redis: Redis | None = None,
        route_limits: Mapping[tuple[str, str], RateLimit] | None = None,
        default_limit: RateLimit | None = DEFAULT_RATE_LIMIT,
        excluded_paths: Iterable[str] = ("/health", "/ready", "/docs", "/openapi.json"),
        key_prefix: str = "cinema:rate_limit",
    ) -> None:
        if redis is None and redis_url is None:
            raise ValueError("Cần redis hoặc redis_url")
        self.app = app
        self.redis = redis if redis is not None else redis_from_url(str(redis_url))
        self._owns_redis = redis is None
        self.route_limits = dict(DEFAULT_ROUTE_LIMITS if route_limits is None else route_limits)
        self.default_limit = default_limit
        self.excluded_paths = frozenset(excluded_paths)
        self.fail_closed_paths = frozenset(path for _, path in self.route_limits)
        self.key_prefix = key_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._handle_lifespan(scope, receive, send)
            return
        path = scope.get("path", "")
        if scope["type"] != "http" or path in self.excluded_paths:
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        limit = self.route_limits.get((method, path), self.default_limit)
        if limit is None:
            await self.app(scope, receive, send)
            return

        try:
            current, retry_after = await self._increment(scope, method, path, limit)
        except Exception:
            logger.exception("Không kết nối được Redis cho rate limit", extra={"path": path})
            if path in self.fail_closed_paths:
                await self._send_error(
                    send,
                    scope,
                    status_code=503,
                    code="DEPENDENCY_UNAVAILABLE",
                    message="Dịch vụ tạm thời không khả dụng.",
                )
                return
            await self.app(scope, receive, send)
            return

        if current > limit.requests:
            await self._send_error(
                send,
                scope,
                status_code=429,
                code="RATE_LIMITED",
                message="Gửi quá nhiều yêu cầu. Vui lòng thử lại sau.",
                extra_headers=[
                    (b"retry-after", str(retry_after).encode()),
                    (b"x-ratelimit-limit", str(limit.requests).encode()),
                    (b"x-ratelimit-remaining", b"0"),
                ],
            )
            return

        remaining = limit.requests - current

        async def add_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-ratelimit-limit", str(limit.requests).encode()),
                    (b"x-ratelimit-remaining", str(remaining).encode()),
                ]
            await send(message)

        await self.app(scope, receive, add_headers)

    async def _increment(
        self, scope: Scope, method: str, path: str, limit: RateLimit
    ) -> tuple[int, int]:
        now = int(time.time())
        window = now // limit.window_seconds
        retry_after = max(1, (window + 1) * limit.window_seconds - now)
        identity = hashlib.sha256(_identity(scope, limit).encode()).hexdigest()
        route = hashlib.sha256(f"{method}:{path}".encode()).hexdigest()[:20]
        key = f"{self.key_prefix}:{route}:{identity}:{window}"

        pipeline = self.redis.pipeline(transaction=True)
        pipeline.incr(key)
        pipeline.expire(key, limit.window_seconds + 1)
        result = await pipeline.execute()
        return int(result[0]), retry_after

    async def _send_error(
        self,
        send: Send,
        scope: Scope,
        *,
        status_code: int,
        code: str,
        message: str,
        extra_headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        body = json.dumps(
            {
                "error": {"code": code, "message": message},
                "request_id": scope.get("state", {}).get("request_id", "unknown"),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        headers = [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode()),
            *(extra_headers or []),
        ]
        await send({"type": "http.response.start", "status": status_code, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def _handle_lifespan(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def close_after_shutdown(message: Message) -> None:
            await send(message)
            if message["type"] == "lifespan.shutdown.complete" and self._owns_redis:
                await self.redis.aclose()

        await self.app(scope, receive, close_after_shutdown)
