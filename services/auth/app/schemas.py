from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from common.schemas import Vehicle


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=1, max_length=64)
    role: Literal["customer", "driver"] = "customer"
    # Bắt buộc với tài xế
    phone: str = Field(default="", max_length=20, pattern=r"^[0-9+ .()-]*$")
    vehicle: Vehicle | None = None

    @field_validator("username")
    @classmethod
    def lowercase(cls, value: str) -> str:
        return value.lower()


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def lowercase(cls, value: str) -> str:
        return value.strip().lower()


class User(BaseModel):
    username: str
    full_name: str
    # Không đăng ký được tài khoản admin: chỉ tạo sẵn lúc khởi động
    role: Literal["customer", "driver", "admin"]
    vehicle: Vehicle | None = None


PHONE = r"^[0-9+ .()-]*$"


class DriverProfile(BaseModel):
    """Hồ sơ tài xế, chỉ trao đổi giữa các service."""

    id: int
    username: str
    full_name: str
    phone: str
    vehicle: Vehicle | None
    plate: str
    vehicle_model: str
    vehicle_color: str
    created_at: datetime


class DriverChanges(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=64)
    phone: str | None = Field(default=None, max_length=20, pattern=PHONE)
    vehicle: Vehicle | None = None
    plate: str | None = Field(default=None, max_length=20)
    vehicle_model: str | None = Field(default=None, max_length=64)
    vehicle_color: str | None = Field(default=None, max_length=32)


class NewDriver(DriverChanges):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=1, max_length=64)
    vehicle: Vehicle
