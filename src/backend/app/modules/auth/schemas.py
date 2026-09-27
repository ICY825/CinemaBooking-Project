from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field

from app.common.schemas.fields import Password, Phone


class RegisterRequest(BaseModel):
    email: EmailStr
    password: Password
    full_name: str = Field(min_length=2, max_length=120)
    phone: Phone | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105 - kiểu token OAuth2, không phải secret
    expires_in: int  # số giây đến khi access token hết hạn


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: Password


class MessageResponse(BaseModel):
    message: str
