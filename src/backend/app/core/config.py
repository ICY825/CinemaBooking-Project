from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "Cinema Booking"
    ENVIRONMENT: str = "development"

    # MySQL 8 trong compose; chạy local trỏ tới MySQL trên máy (xem src/backend/.env.example).
    DATABASE_URL: str = "mysql+pymysql://cinema:cinema@mysql:3306/cinema_booking?charset=utf8mb4"
    REDIS_URL: str = "redis://redis:6379/0"
    # Chạy local không có Redis thì tắt, nếu không đăng nhập sẽ bị 503 (xem middleware/rate_limit).
    RATE_LIMIT_ENABLED: bool = True

    # Không đặt default: thiếu biến này thì ứng dụng dừng ngay khi khởi động thay vì
    # chạy với secret ai cũng biết.
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    RESET_TOKEN_EXPIRE_MINUTES: int = 30

    # Thời gian giữ ghế khi đặt vé (PRD F5.2), dùng từ task 4.2.
    SEAT_HOLD_MINUTES: int = 10

    # SPA do Nginx phục vụ cùng origin với API; CORS chỉ cần khi mở frontend từ nơi khác.
    CORS_ORIGINS: list[str] = ["http://localhost:8080", "http://127.0.0.1:8080"]
    # Địa chỉ giao diện, dùng dựng liên kết trong email (đặt lại mật khẩu...).
    PUBLIC_APP_URL: str = "http://localhost:8080"

    # SMTP dev: MailHog trong compose.
    SMTP_HOST: str = "mailhog"
    SMTP_PORT: int = 1025
    SMTP_TIMEOUT_SECONDS: float = 10.0
    SMTP_FROM: str = "Cinema Booking <no-reply@cinema.example.com>"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
