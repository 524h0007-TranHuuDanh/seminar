from pydantic import BaseModel, Field

from common.schemas import MAX_ACTIVE_ORDERS, MAX_DROPS, LatLng, Vehicle


class RouteRequest(BaseModel):
    # Các điểm đã đúng thứ tự đi: điểm xuất phát + các điểm lấy + các điểm giao
    stops: list[LatLng] = Field(min_length=2, max_length=1 + MAX_ACTIVE_ORDERS + MAX_DROPS)
    vehicle: Vehicle = "bike"


class RouteResponse(BaseModel):
    path: list[tuple[float, float]]
