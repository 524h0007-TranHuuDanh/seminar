"""Hợp đồng giữa service và nhà cung cấp bản đồ (cái "port" trong kiến trúc ports & adapters).

Service chỉ nói chuyện với `MapProvider`. Mỗi nhà cung cấp là một adapter cài đặt hợp đồng
này: tự lo URL, cách gắn key, tên tham số, cách đọc response và cách dịch lỗi. Đổi nhà
cung cấp = đổi MAP_PROVIDER trong .env; thêm nhà cung cấp mới = thêm một adapter.

Hợp đồng viết bằng ngôn ngữ của service (mét, giây, Vehicle, GeocodeResult), không bằng
khái niệm riêng của ai: không có `sessiontoken`, `travelMode`, `overview_polyline` ở đây.
"""

from dataclasses import dataclass
from typing import Protocol

from common.errors import ProblemError
from common.schemas import GeocodeResult, LatLng, Suggestion, Vehicle


@dataclass(frozen=True)
class Leg:
    distance_m: float
    duration_s: float


@dataclass(frozen=True)
class Route(Leg):
    # [(lat, lng), ...] đã giải mã, frontend vẽ được luôn
    path: list[tuple[float, float]]


class MapProvider(Protocol):
    # Mã máy ("goong", "google"): gắn vào mọi place_id trả ra, và làm khoá cache
    name: str
    # Tên hiện cho người đọc trong thông báo lỗi
    label: str
    # Phương tiện của service -> giá trị nhà cung cấp hiểu. Thiếu key = không hỗ trợ.
    vehicles: dict[Vehicle, str]
    # True khi nhà cung cấp tính tiền theo phiên Autocomplete và chỉ chốt phiên khi thật sự
    # nhận được lời gọi Place Detail kèm session token (xem services/places.py)
    detail_closes_session: bool
    # Dòng ghi công hiện ở góc bản đồ
    attribution: str

    async def autocomplete(
        self, query: str, session_token: str | None, near: tuple[float, float], limit: int
    ) -> list[Suggestion]: ...

    async def place_detail(self, place_id: str, session_token: str | None) -> GeocodeResult: ...

    async def geocode(self, address: str) -> GeocodeResult: ...

    async def reverse_geocode(self, lat: float, lng: float) -> GeocodeResult: ...

    async def matrix(
        self, origins: list[LatLng], destinations: list[LatLng], vehicle: Vehicle
    ) -> list[list[Leg | None]]:
        """rows[i][j]: từ origins[i] tới destinations[j]; None nếu không có đường."""

    async def route(self, origin: LatLng, destination: LatLng, vehicle: Vehicle) -> Route: ...

    def basemap_problem(self) -> ProblemError | None:
        """Lỗi cấu hình bản đồ nền (thiếu key), None nếu đã sẵn sàng."""

    async def basemap_style(self, page_url: str) -> dict:
        """Style MapLibre hoàn chỉnh. `page_url` là trang sẽ hiển thị bản đồ: key bản đồ bị
        khoá theo URL, server phải gửi Referer giống browser."""

    def basemap_fallback(self) -> dict | None:
        """Khi basemap_style lỗi: dict trả thẳng cho frontend, hoặc None nếu không có."""

    async def aclose(self) -> None: ...


def provider_vehicle(provider: MapProvider, vehicle: Vehicle) -> str:
    """Phương tiện của service -> giá trị của nhà cung cấp, hoặc 400 nếu họ không hỗ trợ."""
    try:
        return provider.vehicles[vehicle]
    except KeyError:
        supported = ", ".join(provider.vehicles)
        raise ProblemError(
            400,
            "Unsupported vehicle",
            f"{provider.label} không hỗ trợ phương tiện '{vehicle}'. Dùng một trong: {supported}.",
        ) from None
