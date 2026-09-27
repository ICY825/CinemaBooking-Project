"""Adapter SMTP (MailHog khi dev).

Gọi trong background task (và sau này trong worker Celery, task 3.4): gửi mail lỗi chỉ được
ghi log, không bao giờ làm hỏng request đã tạo ra nó.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from app.core.config import settings


logger = logging.getLogger(__name__)


def send_email(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(
            settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.SMTP_TIMEOUT_SECONDS
        ) as smtp:
            smtp.send_message(msg)
    except OSError:
        # Không log địa chỉ người nhận hay nội dung: body có thể chứa liên kết đặt lại mật khẩu.
        logger.exception("Không gửi được email", extra={"subject": subject})
