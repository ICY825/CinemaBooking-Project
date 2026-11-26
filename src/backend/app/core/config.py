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

    # Đặt vé (PRD F5.2): thời gian giữ ghế, số ghế tối đa mỗi đơn, số đơn đang giữ ghế tối đa
    # của một khách (chống giữ ghế tràn lan, không cần Redis).
    SEAT_HOLD_MINUTES: int = 10
    MAX_SEATS_PER_RESERVATION: int = 8
    MAX_PENDING_RESERVATIONS_PER_USER: int = 2
    # Vé, check-in, hoá đơn (task 5.2, 6.2). Khoá ký QR để trống thì dẫn xuất từ JWT_SECRET_KEY.
    TICKET_SIGNING_KEY: str = ""
    CHECKIN_OPENS_MINUTES_BEFORE: int = 30
    CHECKIN_CLOSES_MINUTES_AFTER: int = 15
    VAT_RATE_PERCENT: int = 10  # giá vé, combo đã gồm thuế GTGT
    LOYALTY_VND_PER_POINT: int = 10_000  # 1 điểm thành viên cho mỗi 10.000đ thanh toán
    # Chính sách hoàn/đổi vé (SPEC mục 8): mốc giờ trước suất chiếu và tỉ lệ hoàn.
    REFUND_FULL_HOURS: int = 24
    REFUND_PARTIAL_HOURS: int = 2
    REFUND_PARTIAL_PERCENT: int = 70

    # Job nền trong tiến trình API: nhả ghế của đơn hết hạn (tạm thay Celery beat, task 3.4).
    # Test tắt đi để tự gọi `expire_overdue`.
    BACKGROUND_JOBS_ENABLED: bool = True
    EXPIRE_JOB_INTERVAL_SECONDS: int = 30

    # Thanh toán (task 5.1). Địa chỉ công khai của API để dựng URL trả về/IPN cho cổng.
    PUBLIC_API_URL: str = "http://localhost:8000"
    # Cổng giả: khoá ký kết quả. Cổng giả (checkout mock, IPN mock, simulate) bị tắt hẳn khi
    # ENVIRONMENT=production, nên giá trị mặc định này không bao giờ bảo vệ tiền thật.
    PAYMENT_MOCK_SECRET: str = "mock-payment-secret-chi-dung-cho-dev"  # noqa: S105
    # VNPay sandbox: để trống TMN_CODE/HASH_SECRET thì tắt provider vnpay.
    VNPAY_TMN_CODE: str = ""
    VNPAY_HASH_SECRET: str = ""
    VNPAY_PAY_URL: str = "https://sandbox.vnpayment.vn/paymentv2/vpcpay.html"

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
