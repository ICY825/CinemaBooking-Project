"""Request ID, envelope lỗi và rate limit, dùng app FastAPI tối thiểu + Redis giả."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware import (
    AppError,
    RateLimit,
    RateLimitMiddleware,
    RequestIDMiddleware,
    register_exception_handlers,
)


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self.redis = redis
        self.key = ""

    def incr(self, key: str) -> FakePipeline:
        self.redis.keys.append(key)
        self.key = key
        return self

    def expire(self, key: str, seconds: int) -> FakePipeline:
        return self

    async def execute(self) -> list[int | bool]:
        if self.redis.unavailable:
            raise ConnectionError("Redis không chạy")
        self.redis.counts[self.key] = self.redis.counts.get(self.key, 0) + 1
        return [self.redis.counts[self.key], True]


class FakeRedis:
    def __init__(self, *, unavailable: bool = False) -> None:
        self.counts: dict[str, int] = {}  # đếm riêng theo khoá như INCR của Redis
        self.keys: list[str] = []
        self.unavailable = unavailable

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        return FakePipeline(self)


def _app(redis: FakeRedis | None = None, default_limit: RateLimit | None = None) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    if redis is not None:
        app.add_middleware(
            RateLimitMiddleware,
            redis=redis,  # type: ignore[arg-type]
            route_limits={
                ("POST", "/login"): RateLimit(2, 60),
                ("POST", "/book"): RateLimit(1, 60, per_user=True),
            },
            default_limit=default_limit,
        )
    app.add_middleware(RequestIDMiddleware)

    @app.post("/login")
    def login() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/book")
    def book() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/open")
    def open_route() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/boom")
    def boom() -> None:
        raise AppError("INVALID_STATE", "Không hợp lệ.", status_code=409, details={"x": 1})

    @app.get("/crash")
    def crash() -> None:
        raise RuntimeError("secret internals")

    return app


def test_request_id_is_echoed_and_unsafe_value_is_replaced():
    client = TestClient(_app())
    res = client.get("/open", headers={"X-Request-ID": "abc-123"})
    assert res.headers["x-request-id"] == "abc-123"

    res = client.get("/open", headers={"X-Request-ID": "bad value\nwith newline"})
    assert res.headers["x-request-id"].startswith("req-")
    assert client.get("/open").headers["x-request-id"].startswith("req-")


def test_app_error_uses_envelope_with_request_id():
    client = TestClient(_app())
    res = client.get("/boom", headers={"X-Request-ID": "trace-1"})
    assert res.status_code == 409
    assert res.json() == {
        "error": {"code": "INVALID_STATE", "message": "Không hợp lệ.", "details": {"x": 1}},
        "request_id": "trace-1",
    }


def test_unknown_route_and_unhandled_error_hide_internals():
    client = TestClient(_app(), raise_server_exceptions=False)
    res = client.get("/missing")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "RESOURCE_NOT_FOUND"

    res = client.get("/crash")
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "secret internals" not in res.text


def test_rate_limit_returns_429_with_retry_after_and_hides_ip():
    redis = FakeRedis()
    client = TestClient(_app(redis))
    assert client.post("/login").status_code == 200
    second = client.post("/login")
    assert second.status_code == 200
    assert second.headers["x-ratelimit-remaining"] == "0"

    res = client.post("/login")
    assert res.status_code == 429
    assert res.json()["error"]["code"] == "RATE_LIMITED"
    assert int(res.headers["retry-after"]) >= 1
    assert "testclient" not in redis.keys[0]  # IP được băm trước khi làm khoá Redis

    # Route không có giới hạn riêng và default_limit=None: không đếm.
    assert client.get("/open").status_code == 200


def test_rate_limit_fails_closed_on_sensitive_route_only():
    client = TestClient(_app(FakeRedis(unavailable=True), default_limit=RateLimit(100, 60)))
    res = client.post("/login")
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert client.get("/open").status_code == 200


def test_per_user_limit_counts_by_token_subject_not_ip():
    from datetime import timedelta

    from app.core.security import create_token

    redis = FakeRedis()
    client = TestClient(_app(redis))

    def book(user_id: int | None):
        token = create_token(user_id, "access", 0, timedelta(minutes=5)) if user_id else None
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return client.post("/book", headers=headers)

    assert book(1).status_code == 200
    assert book(1).status_code == 429  # cùng người: hết lượt
    assert book(2).status_code == 200  # người khác cùng IP vẫn được
    assert book(None).status_code == 200  # không token: đếm theo IP
    assert book(None).status_code == 429
