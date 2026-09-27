"""Tạo tài khoản admin từ dòng lệnh (môi trường không chạy seed demo).

    python scripts/create_admin.py --email boss@example.com --name "Quản trị"

Mật khẩu được hỏi qua prompt (không hiện trên màn hình, không lưu vào lịch sử shell).
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import TypeAdapter, ValidationError

from app.common.enums import UserRole
from app.common.schemas.fields import Password
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.modules.users import repository as users_repository


def main() -> int:
    parser = argparse.ArgumentParser(description="Tạo tài khoản admin")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True, help="họ tên hiển thị")
    args = parser.parse_args()

    password = getpass.getpass("Mật khẩu: ")
    try:
        TypeAdapter(Password).validate_python(password)
    except ValidationError as exc:
        print(exc.errors()[0]["msg"].removeprefix("Value error, "), file=sys.stderr)
        return 1
    if getpass.getpass("Nhập lại mật khẩu: ") != password:
        print("Hai lần nhập không khớp.", file=sys.stderr)
        return 1

    email = args.email.strip().lower()
    with SessionLocal() as db:
        if users_repository.email_exists(db, email):
            print(f"Email {email} đã tồn tại.", file=sys.stderr)
            return 1
        user = users_repository.create(
            db,
            email=email,
            password_hash=hash_password(password),
            full_name=args.name,
            phone=None,
            role=UserRole.ADMIN.value,
        )
        db.commit()
    print(f"Đã tạo admin #{user.id}: {user.email}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
