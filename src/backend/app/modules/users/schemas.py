from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.common.enums import UserRole
from app.common.schemas.fields import Password, Phone


class UserOut(BaseModel):
    """Không bao giờ có `password_hash` hay `token_version`."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    phone: str | None
    role: UserRole
    is_active: bool
    cinema_id: int | None
    loyalty_points: int
    row_version: int
    created_at: datetime | None


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=120)
    phone: Phone | None = None
    row_version: int  # khoá lạc quan: phiên bản client đọc được lần cuối


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: Password


class UserCreate(BaseModel):
    email: EmailStr
    password: Password
    full_name: str = Field(min_length=2, max_length=120)
    phone: Phone | None = None
    role: UserRole = UserRole.STAFF
    cinema_id: int | None = None


class UserAdminUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=120)
    phone: Phone | None = None
    role: UserRole | None = None
    is_active: bool | None = None
    cinema_id: int | None = None
    row_version: int
