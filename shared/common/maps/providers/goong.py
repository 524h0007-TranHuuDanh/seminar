"""Adapter Goong Maps API (rsapi.goong.io) — nhà cung cấp mặc định.

Toàn bộ chi tiết riêng của Goong nằm ở đây và ở `goong_client.py`: đường dẫn, tên tham số,
cách đọc response, cách hiểu `status` trong body, style bản đồ nền.
"""

import asyncio

from common.maps import goong_client
from common.maps.config import settings
from common.errors import ProblemError
from common.maps.goong_client import get_json, get_map_json, is_no_match, raise_for_payload_status
from common.maps.polyline import decode_polyline
from common.maps.providers.base import Leg, Route, provider_vehicle
from common.schemas import GeocodeResult, LatLng, Suggestion, Vehicle

AUTOCOMPLETE_PATH = "/Place/AutoComplete"
DETAIL_PATH = "/Place/Detail"
GEOCODE_PATH = "/Geocode"
DISTANCE_PATH = "/DistanceMatrix"
DIRECTION_PATH = "/Direction"

STYLE_URL = "https://tiles.goong.io/assets/goong_map_web.json"
# Các trường TileJSON mà nguồn vector của MapLibre hiểu được khi nhúng thẳng vào style
_SOURCE_FIELDS = ("tiles", "minzoom", "maxzoom", "bounds", "scheme", "attribution")


class GoongProvider:
    name = "goong"
    label = "Goong"
    # Goong hỗ trợ đủ phương tiện của app, tên cũng trùng
    vehicles: dict[Vehicle, str] = {"bike": "bike", "car": "car", "truck": "truck"}
    # Chưa có tài liệu Goong nói phiên chỉ chốt khi có Place Detail, nên giữ hành vi cũ:
    # Place Detail đã có trong cache thì trả từ cache
    detail_closes_session = False
    attribution = "© Goong"

    # ------------------------------------------------------------------ Autocomplete

    async def autocomplete(
        self, query: str, session_token: str | None, near: tuple[float, float], limit: int
    ) -> list[Suggestion]:
        lat, lng = near
        params: dict = {
            "input": query,
            # Chỉ ưu tiên xếp hạng quanh điểm này, không lọc. Không gửi `radius` (xem config.py).
            "location": f"{lat},{lng}",
            "limit": limit,
        }
        if session_token:
            # Gộp cả phiên gõ thành 1 lần tính tiền thay vì mỗi ký tự một lần
            params["sessiontoken"] = session_token

        payload = await get_json(AUTOCOMPLETE_PATH, params=params)
        # Đang gõ dở chưa khớp gì là bình thường, trả danh sách rỗng chứ không ném lỗi
        if is_no_match(payload):
            return []
        raise_for_payload_status(payload)

        return [
            Suggestion(place_id=item["place_id"], description=item["description"], provider=self.name)
            for item in payload.get("predictions") or []
        ]

    async def place_detail(self, place_id: str, session_token: str | None) -> GeocodeResult:
        params: dict = {"place_id": place_id}
        if session_token:
            # Gọi Detail kèm token là bước chốt phiên autocomplete: Goong tính tiền 1 lần cho
            # cả phiên gõ. Thiếu token thì phiên bị bỏ lửng, từng lần gõ bị tính lẻ.
            params["sessiontoken"] = session_token

        payload = await get_json(DETAIL_PATH, params=params)
        if not is_no_match(payload):
            raise_for_payload_status(payload)

        # Detail trả `result` là một object, không phải mảng `results` như /Geocode
        result = payload.get("result")
        if is_no_match(payload) or not result:
            raise ProblemError(404, "Place not found", "Goong không có địa điểm nào với place_id này.")

        location = result["geometry"]["location"]
        return GeocodeResult(
            lat=location["lat"],
            lng=location["lng"],
            formatted_address=result["formatted_address"],
            place_id=result.get("place_id", place_id),
            provider=self.name,
        )

    # ------------------------------------------------------------------ Geocoding

    async def geocode(self, address: str) -> GeocodeResult:
        return await self._geocode({"address": address})

    async def reverse_geocode(self, lat: float, lng: float) -> GeocodeResult:
        return await self._geocode({"latlng": f"{lat},{lng}"})

    async def _geocode(self, query: dict[str, str]) -> GeocodeResult:
        payload = await get_json(GEOCODE_PATH, params=query)
        if not is_no_match(payload):
            raise_for_payload_status(payload)

        results = payload.get("results") or []
        if is_no_match(payload) or not results:
            raise ProblemError(404, "Address not found", "Goong không tìm thấy địa chỉ nào khớp.")

        top = results[0]
        location = top["geometry"]["location"]
        return GeocodeResult(
            lat=location["lat"],
            lng=location["lng"],
            formatted_address=top["formatted_address"],
            place_id=top.get("place_id", ""),
            provider=self.name,
        )

    # ------------------------------------------------------------------ Distance + Directions

    async def matrix(
        self, origins: list[LatLng], destinations: list[LatLng], vehicle: Vehicle
    ) -> list[list[Leg | None]]:
        params = {
            # Nhiều điểm trong một request, ngăn bằng "|"
            "origins": "|".join(f"{p.lat},{p.lng}" for p in origins),
            "destinations": "|".join(f"{p.lat},{p.lng}" for p in destinations),
            "vehicle": provider_vehicle(self, vehicle),
        }

        payload = await get_json(DISTANCE_PATH, params=params)
        raise_for_payload_status(payload)

        rows = payload.get("rows") or []
        if len(rows) != len(origins) or any(len(row.get("elements") or []) != len(destinations) for row in rows):
            raise ProblemError(502, "Upstream error", "Goong trả về ma trận thiếu phần tử.")
        return [
            [
                Leg(distance_m=e["distance"]["value"], duration_s=e["duration"]["value"])
                if e.get("status") in (None, "OK")
                else None
                for e in row["elements"]
            ]
            for row in rows
        ]

    async def route(self, origin: LatLng, destination: LatLng, vehicle: Vehicle) -> Route:
        params = {
            "origin": f"{origin.lat},{origin.lng}",
            "destination": f"{destination.lat},{destination.lng}",
            "vehicle": provider_vehicle(self, vehicle),
        }

        payload = await get_json(DIRECTION_PATH, params=params)
        raise_for_payload_status(payload)

        routes = payload.get("routes") or []
        if not routes or not routes[0].get("legs"):
            raise ProblemError(
                404, "Route not found", "Không tìm được đường đi giữa hai điểm với phương tiện này."
            )

        top = routes[0]
        leg = top["legs"][0]
        return Route(
            distance_m=leg["distance"]["value"],
            duration_s=leg["duration"]["value"],
            path=decode_polyline(top["overview_polyline"]["points"]),
        )

    # ------------------------------------------------------------------ Bản đồ nền

    def basemap_problem(self) -> ProblemError | None:
        if settings.goong_maptiles_key:
            return None
        return ProblemError(
            503,
            "Map not configured",
            "Chưa có GOONG_MAPTILES_KEY trong .env. Tạo Maptiles key ở account.goong.io rồi điền vào.",
        )

    async def basemap_style(self, page_url: str) -> dict:
        """Nếu để browser tự tải, nó phải chờ nối tiếp: style (~1,6-2s) rồi mới biết cần
        TileJSON (~0,9s mỗi nguồn), rồi mới tới tile đầu tiên — khoảng 4 giây màn hình trống.
        Ở đây server tải style, nhúng luôn nội dung TileJSON vào từng nguồn. Browser nhận
        style hoàn chỉnh và tải tile ngay.

        Maptiles key vẫn tới browser (nằm trong URL tile), đúng thiết kế: key này được bảo vệ
        bằng khoá URL trong dashboard Goong, không phải bằng việc giấu đi.
        """
        document = await get_map_json(STYLE_URL, page_url=page_url)
        sources = {name: src for name, src in document.get("sources", {}).items() if "url" in src}
        # URL TileJSON của Goong đã kèm sẵn key, không gắn thêm
        tilejsons = await asyncio.gather(
            *(get_map_json(src["url"], page_url=page_url, add_key=False) for src in sources.values())
        )
        for (name, src), tilejson in zip(sources.items(), tilejsons, strict=True):
            if not tilejson.get("tiles"):
                raise ProblemError(502, "Upstream error", f"TileJSON của nguồn '{name}' không có danh sách tile.")
            inlined = {key: tilejson[key] for key in _SOURCE_FIELDS if key in tilejson}
            kept = {key: value for key, value in src.items() if key != "url"}
            document["sources"][name] = {**kept, **inlined}
        return document

    def basemap_fallback(self) -> dict | None:
        # Server không tải được style thì đưa URL cho browser tự tải
        return {"style_url": f"{STYLE_URL}?api_key={settings.goong_maptiles_key}"}

    async def aclose(self) -> None:
        await goong_client.client.aclose()
        await goong_client.map_client.aclose()
