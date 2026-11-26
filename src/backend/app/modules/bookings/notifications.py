"""Gửi email vé sau khi đơn được xác nhận (task 5.2).

PDF và nội dung dựng ngay trong request (cần session DB còn mở); chỉ việc gửi SMTP chạy trong
BackgroundTasks, lỗi gửi mail chỉ ghi log, không làm hỏng giao dịch đã commit.
"""

from __future__ import annotations

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.integrations.email.service import send_email
from app.modules.bookings import ticket_service


def queue_ticket_email(background: BackgroundTasks, db: Session, reservation_id: int) -> None:
    message = ticket_service.ticket_email(db, reservation_id)
    if message is not None:
        to, subject, body, attachments = message
        background.add_task(send_email, to, subject, body, attachments)
