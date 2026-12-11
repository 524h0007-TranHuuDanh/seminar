from typing import Literal

from pydantic import BaseModel, Field, field_validator

from common.schemas import MAX_DROPS, LatLng, Vehicle


class QuoteRequest(BaseModel):
    pickup: LatLng
    drops: list[LatLng] = Field(min_length=1, max_length=MAX_DROPS)
    # True: tự sắp xếp thứ tự giao cho ngắn nhất. False: giao đúng thứ tự đã nhập.
    optimize: bool = True


class VehicleQuote(BaseModel):
    vehicle: Vehicle
    name: str
    capacity: str
    available: bool
    reason: str | None = None
    distance_km: float = 0
    duration_min: int = 0
    base_fee_vnd: int = 0
    distance_fee_vnd: int = 0
    stop_fee_vnd: int = 0
    fee_vnd: int = 0


class MatrixStats(BaseModel):
    requests: int = Field(description="Số lời gọi Distance Matrix đã gửi đi")
    elements: int = Field(description="Số ô ma trận đã hỏi nhà cung cấp (đơn vị tính tiền)")
    cached: int = Field(description="Số cặp điểm lấy từ cache")


class QuoteResponse(BaseModel):
    # Thứ tự giao: chỉ số trong `drops` của request
    order: list[int]
    # Số km tiết kiệm được so với giao theo thứ tự đã nhập
    saved_km: float
    vehicles: list[VehicleQuote]
    matrix: MatrixStats


class Stop(LatLng):
    address: str = Field(min_length=1, max_length=300)
    contact_name: str = Field(default="", max_length=64)
    phone: str = Field(default="", max_length=20, pattern=r"^[0-9+ .()-]*$")
    note: str = Field(default="", max_length=200)


class OrderRequest(BaseModel):
    pickup: Stop
    drops: list[Stop] = Field(min_length=1, max_length=MAX_DROPS)
    optimize: bool = True
    vehicle: Vehicle
    # Giá người dùng đang thấy; server tính lại, lệch thì báo chứ không âm thầm đổi giá
    expected_fee_vnd: int = Field(ge=0)
    voucher_code: str = Field(default="", max_length=20)
    expected_discount_vnd: int = Field(default=0, ge=0)


class Reason(BaseModel):
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("reason")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Cần ghi lý do.")
        return value.strip()


class CancelRequest(BaseModel):
    reason: str = Field(default="", max_length=200)


class Rating(BaseModel):
    stars: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=300)


# pending: chờ tài xế -> accepted: tài xế đến lấy -> delivering: đang giao
#   -> completed (giao được ít nhất một điểm) hoặc failed (không giao được điểm nào)
OrderStatus = Literal["pending", "accepted", "delivering", "completed", "failed", "cancelled"]


class Driver(BaseModel):
    full_name: str
    phone: str
    rating: float | None = None
    rating_count: int = 0
    plate: str = ""
    vehicle_model: str = ""


class DriverCard(Driver):
    """Hồ sơ tài xế cho khách của đơn xem."""

    vehicle: Vehicle
    vehicle_name: str
    vehicle_color: str
    joined: str
    completed: int
    success_rate: float | None
    reviews: list["Review"]


class Event(BaseModel):
    id: int
    message: str
    at: str


class FailedStop(BaseModel):
    stop: int
    reason: str


class Order(BaseModel):
    id: int
    status: OrderStatus
    # Số điểm giao đã giao xong, và cụ thể là những điểm nào (chỉ số trong `stops`)
    delivered: int
    done: list[int]
    # Điểm giao không giao được, kèm lý do
    failed: list[FailedStop]
    # True: khách yêu cầu giao đúng thứ tự trong `stops`
    keep_order: bool
    driver: Driver | None
    vehicle: Vehicle
    vehicle_name: str
    distance_km: float
    duration_min: int
    # Cước vận chuyển; khách trả fee_vnd - discount_vnd, tài xế vẫn nhận đủ fee_vnd
    fee_vnd: int
    discount_vnd: int
    voucher_code: str | None
    rating: int | None
    rating_comment: str
    events: list[Event]
    # Điểm lấy hàng đứng đầu, các điểm giao theo thứ tự đi
    stops: list[Stop]
    created_at: str


class StopDone(BaseModel):
    """Điểm tài xế vừa làm xong: 0 là đã lấy hàng, i >= 1 là đã giao điểm i."""

    stop: int = Field(ge=0, le=MAX_DROPS)


class StopFailed(Reason):
    stop: int = Field(ge=1, le=MAX_DROPS)


class TripStep(Stop):
    order_id: int
    stop: int


class TripPlan(BaseModel):
    mode: Literal["distance", "time"]
    # Vị trí tài xế vừa làm xong việc gần nhất; None khi chuyến chưa bắt đầu
    start: LatLng | None
    steps: list[TripStep]
    distance_km: float
    duration_min: int
    # So với chạy xong từng đơn một theo thứ tự nhận
    saved_km: float
    saved_min: int


class Review(BaseModel):
    order_id: int
    stars: int
    comment: str


class Location(LatLng):
    address: str = Field(default="", max_length=300)


class PickupDistance(BaseModel):
    order_id: int
    distance_km: float
    duration_min: int


class PickupDistances(BaseModel):
    # Rỗng khi tài xế chưa đặt vị trí
    distances: list[PickupDistance]
    matrix: MatrixStats


class DriverBoard(BaseModel):
    location: Location | None
    # False: đã nhận đơn nhưng chưa bấm chấp nhận lộ trình, xe chưa chạy
    started: bool
    active: list[Order]
    max_orders: int
    max_drops: int
    available: list[Order]
    history: list[Order]
    completed_count: int
    earned_vnd: int
    rating: float | None
    rating_count: int
    reviews: list[Review]
    online: bool
    # Bật điều phối: `available` chỉ có đơn đang nổ cho mình, `offers` là số giây còn lại
    dispatch: bool
    offers: dict[int, int]


class Online(BaseModel):
    online: bool


class DriverIds(BaseModel):
    driver_ids: list[int] = Field(max_length=500)


class DriverSettings(BaseModel):
    online: bool | None = None
    behavior: Literal["manual", "accept", "reject", "ignore"] | None = None
    location: Location | None = None
    base_completed: int | None = Field(default=None, ge=0, le=100_000)
    base_failed: int | None = Field(default=None, ge=0, le=100_000)
    base_cancelled: int | None = Field(default=None, ge=0, le=100_000)
    base_rating: float | None = Field(default=None, ge=1, le=5)
    base_rating_count: int | None = Field(default=None, ge=0, le=100_000)


class Offer(BaseModel):
    order_id: int
    # None: thu lại lời mời
    driver_id: int | None
    seconds: int = Field(default=20, ge=5, le=600)


class BotAction(BaseModel):
    order_id: int
    driver_id: int
    vehicle: Vehicle
    action: Literal["accept", "reject"]


class DispatchSwitch(BaseModel):
    enabled: bool


class AdminSummary(BaseModel):
    orders: list[Order]
    total: int
    by_status: dict[str, int]
    revenue_vnd: int
    discount_vnd: int


class Arrival(BaseModel):
    driver_id: int
    order_id: int
    stop: int = Field(ge=0, le=MAX_DROPS)
