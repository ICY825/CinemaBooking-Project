import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis import Redis
from sqlalchemy import text

from app.common.schemas.response import UTF8JSONResponse
from app.core.config import settings
from app.core.database import engine
from app.core.logging import configure_logging
from app.middleware import (
    AuditMiddleware,
    RateLimitMiddleware,
    RequestIDMiddleware,
    register_exception_handlers,
)
from app.modules.audit_logs.router import router as audit_logs_router
from app.modules.auth.router import router as auth_router
from app.modules.cinemas.router import auditoriums_router
from app.modules.cinemas.router import router as cinemas_router
from app.modules.movies.router import genres_router
from app.modules.movies.router import router as movies_router
from app.modules.showtimes.router import holidays_router, price_rules_router
from app.modules.showtimes.router import router as showtimes_router
from app.modules.users.router import router as users_router


API_PREFIX = "/api/v1"

API_ROUTERS = (
    auth_router,
    users_router,
    audit_logs_router,
    cinemas_router,
    auditoriums_router,
    movies_router,
    genres_router,
    showtimes_router,
    price_rules_router,
    holidays_router,
)

logger = logging.getLogger(__name__)


def create_app(*, rate_limit: bool = settings.RATE_LIMIT_ENABLED) -> FastAPI:
    """Test tạo app với `rate_limit=False` để không cần Redis và không bị chính giới hạn
    đăng nhập của mình chặn khi đăng nhập nhiều lần trong một phiên test."""
    app = FastAPI(
        title="Cinema Booking API",
        version="1.0.0",
        default_response_class=UTF8JSONResponse,
        swagger_ui_parameters={"persistAuthorization": True},  # giữ token khi tải lại trang
    )
    register_exception_handlers(app)

    # Middleware thêm sau chạy trước: RequestID bọc ngoài cùng để mọi log và lỗi (kể cả 429)
    # đều có request_id.
    if rate_limit:
        app.add_middleware(RateLimitMiddleware, redis_url=settings.REDIS_URL)
    app.add_middleware(AuditMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestIDMiddleware)

    for router in API_ROUTERS:
        app.include_router(router, prefix=API_PREFIX)

    app.add_api_route("/health", health, methods=["GET"], tags=["system"])
    app.add_api_route("/ready", ready, methods=["GET"], tags=["system"])
    return app


def health() -> dict[str, str]:
    """Liveness: tiến trình còn phục vụ được request. Không chạm DB/Redis."""
    return {"status": "healthy"}


def ready() -> UTF8JSONResponse:
    """Readiness: DB và Redis đều phải trả lời. Không lộ chi tiết lỗi trong response.
    Hàm sync nên FastAPI chạy trong threadpool, không chặn event loop khi DB chậm."""
    checks: dict[str, str] = {}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        logger.warning("Readiness: database không phản hồi")
        checks["database"] = "unavailable"

    if settings.RATE_LIMIT_ENABLED:
        redis = Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
        try:
            redis.ping()
            checks["redis"] = "ok"
        except Exception:
            logger.warning("Readiness: Redis không phản hồi")
            checks["redis"] = "unavailable"
        finally:
            redis.close()

    is_ready = all(value == "ok" for value in checks.values())
    return UTF8JSONResponse(
        status_code=200 if is_ready else 503,
        content={"status": "ready" if is_ready else "unavailable", "checks": checks},
    )


configure_logging()
app = create_app()
