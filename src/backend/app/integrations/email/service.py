"""Adapter SMTP (MailHog khi dev).

Gọi trong background task (và sau này trong worker Celery, task 3.4): gửi mail lỗi chỉ được
ghi log, không bao giờ làm hỏng request đã tạo ra nó.
"""

from __future__ import annotations

import logging
import smtplib
from collections.abc import Sequence
from email.message import EmailMessage

from app.core.config import settings


logger = logging.getLogger(__name__)


Attachment = tuple[str, bytes, str]  # (tên file, nội dung, MIME type "application/pdf")


def send_email(to: str, subject: str, body: str, attachments: Sequence[Attachment] = ()) -> None:
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    for filename, content, mime in attachments:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)
    try:
        with smtplib.SMTP(
            settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.SMTP_TIMEOUT_SECONDS
        ) as smtp:
            smtp.send_message(msg)
    except OSError:
        # Không log địa chỉ người nhận hay nội dung: body có thể chứa liên kết đặt lại mật khẩu.
        logger.exception("Không gửi được email", extra={"subject": subject})
