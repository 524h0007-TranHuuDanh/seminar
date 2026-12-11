"""Kiểu dữ liệu đi qua lại giữa các service."""

from typing import Literal

from pydantic import BaseModel, Field

Vehicle = Literal["bike", "car", "truck"]
ProviderName = Literal["goong", "google"]

# Một đơn, cũng như một chuyến gom, tối đa ngần này điểm giao
MAX_DROPS = 8
# Tài xế gom tối đa ngần này đơn cùng lúc
MAX_ACTIVE_ORDERS = 3


class LatLng(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Suggestion(BaseModel):
    place_id: str
    description: str
    # place_id của nhà cung cấp này không dùng được với nhà cung cấp khác
    provider: ProviderName


class GeocodeResult(BaseModel):
    lat: float
    lng: float
    formatted_address: str
    place_id: str
    provider: ProviderName
