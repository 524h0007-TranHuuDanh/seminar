from typing import Literal

from pydantic import BaseModel, Field

from common.schemas import LatLng, Vehicle

PHONE = r"^[0-9+ .()-]*$"
Behavior = Literal["manual", "accept", "reject", "ignore"]


class Weights(BaseModel):
    distance: float = Field(default=45, ge=0, le=100)
    cancel: float = Field(default=15, ge=0, le=100)
    rating: float = Field(default=15, ge=0, le=100)
    success: float = Field(default=10, ge=0, le=100)
    fairness: float = Field(default=15, ge=0, le=100)


class Settings(BaseModel):
    weights: Weights = Field(default_factory=Weights)
    radius_km: float = Field(default=5, gt=0, le=50)
    # Không có ai trong radius_km thì nới gấp đôi dần tới mức này
    max_radius_km: float = Field(default=60, gt=0, le=80)
    queue_size: int = Field(default=3, ge=1, le=10)
    offer_seconds: int = Field(default=20, ge=5, le=600)
    # Tài xế đang giữ ngần này đơn thì không mời thêm; tăng lên để gom đơn
    max_active: int = Field(default=1, ge=1, le=3)
    fair_minutes: float = Field(default=30, gt=0, le=600)
    # Tài xế giả lập chờ ngần này giây rồi mới bấm
    bot_seconds: int = Field(default=5, ge=0, le=60)


class SettingsView(Settings):
    # False: tắt điều phối, mọi tài xế đúng loại xe đều thấy đơn
    enabled: bool = True


class Location(LatLng):
    address: str = Field(default="", max_length=300)


class DriverForm(BaseModel):
    """Các trường admin sửa được; bỏ trống nghĩa là giữ nguyên."""

    full_name: str | None = Field(default=None, min_length=1, max_length=64)
    phone: str | None = Field(default=None, max_length=20, pattern=PHONE)
    vehicle: Vehicle | None = None
    plate: str | None = Field(default=None, max_length=20)
    vehicle_model: str | None = Field(default=None, max_length=64)
    vehicle_color: str | None = Field(default=None, max_length=32)
    online: bool | None = None
    behavior: Behavior | None = None
    location: Location | None = None
    base_completed: int | None = Field(default=None, ge=0, le=100_000)
    base_failed: int | None = Field(default=None, ge=0, le=100_000)
    base_cancelled: int | None = Field(default=None, ge=0, le=100_000)
    base_rating: float | None = Field(default=None, ge=1, le=5)
    base_rating_count: int | None = Field(default=None, ge=0, le=100_000)


class NewDriver(DriverForm):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=1, max_length=64)
    vehicle: Vehicle


class Seed(LatLng):
    """Rải tài xế giả lập quanh một điểm để chạy thử."""

    count: int = Field(default=10, ge=1, le=20)
    spread_km: float = Field(default=2, gt=0, le=20)
    vehicle: Vehicle = "bike"
    behavior: Behavior = "accept"
    # True: rải khắp TP.HCM đủ ba loại xe, bỏ qua điểm, số lượng, bán kính, loại xe ở trên
    city: bool = False
