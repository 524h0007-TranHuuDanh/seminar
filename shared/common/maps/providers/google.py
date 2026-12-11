"""Adapter Google Maps Platform.

Dùng thế hệ API Google khuyến nghị cho dự án mới (các bản legacy không bật được cho project
tạo sau 03/2025):
- Autocomplete + Place Detail: Places API (New)        places.googleapis.com/v1
- Geocoding + reverse:         Geocoding API           maps.googleapis.com/maps/api/geocode
- Distance:                    Routes API, ma trận     routes.googleapis.com/distanceMatrix/v2
- Directions:                  Routes API              routes.googleapis.com/directions/v2
- Bản đồ nền:                  Map Tiles API (2D)      tile.googleapis.com

Bật đủ 4 API (Places API (New), Geocoding API, Routes API, Map Tiles API) trong project,
và project phải gắn billing account của Maps Platform.
"""

import re

from common.maps import google_client
from common.maps.config import settings
from common.errors import ProblemError
from common.maps.polyline import decode_polyline
from common.maps.providers.base import Leg, Route, provider_vehicle
from common.schemas import GeocodeResult, LatLng, Suggestion, Vehicle

PLACES_URL = "https://places.googleapis.com/v1"
GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
ROUTE_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
TILES_URL = "https://tile.googleapis.com"

# Kết quả tiếng Việt, xếp hạng và định dạng theo Việt Nam
LANGUAGE = "vi"
REGION = "vn"

# Goong chỉ có dữ liệu Việt Nam; Google có cả thế giới. Giới hạn gợi ý trong VN để dịch vụ
# giao hàng nội địa không gợi ý "Bến Thành" ở nước khác.
AUTOCOMPLETE_REGIONS = [REGION]
# locationBias chỉ ưu tiên, không lọc. 50 km là mức tối đa API cho phép.
BIAS_RADIUS_M = 50_000.0

# FieldMask: chỉ xin đúng field cần, cũng là chỉ trả tiền cho đúng SKU cần
AUTOCOMPLETE_FIELDS = "suggestions.placePrediction.placeId,suggestions.placePrediction.text.text"
DETAIL_FIELDS = "id,formattedAddress,location"
MATRIX_FIELDS = "originIndex,destinationIndex,status,condition,distanceMeters,duration"
ROUTE_FIELDS = "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline"

# Google quy định session token là chuỗi base64 an toàn cho URL; UUID frontend sinh ra thoả
# điều kiện này. Place ID của Google cũng chỉ gồm các ký tự này, và nó nằm trên path URL nên
# phải chặn ký tự lạ (vd "../") trước khi ghép vào.
_URL_SAFE = re.compile(r"^[A-Za-z0-9_-]{1,512}$")

# Khung Việt Nam, để hỏi dòng ghi công bản quyền dữ liệu bản đồ
_VN_VIEWPORT = {"zoom": 6, "north": 23.4, "south": 8.4, "east": 109.5, "west": 102.1}


def _seconds(duration: str | None) -> float:
    """Routes API trả thời lượng dạng chuỗi "165s" (có thể có phần lẻ "3.5s")."""
    return float((duration or "0s").rstrip("s") or 0)


def _waypoint(point: LatLng) -> dict:
    return {"location": {"latLng": {"latitude": point.lat, "longitude": point.lng}}}


class GoogleProvider:
    name = "google"
    label = "Google Maps"
    # Routes API: TWO_WHEELER là xe máy (khác BICYCLE là xe đạp), có hỗ trợ ở Việt Nam.
    # Xe tải (TRUCK) của Google chỉ
    # có ở Mỹ và Nhật, nên không nhận: thà báo rõ còn hơn âm thầm tính như ô tô.
    vehicles: dict[Vehicle, str] = {"bike": "TWO_WHEELER", "car": "DRIVE"}
    # Places API (New): phiên chỉ chốt khi Place Details được gọi kèm session token; bỏ lửng
    # thì mỗi lần gõ bị tính tiền riêng
    detail_closes_session = True
    attribution = "Google Maps"

    # ------------------------------------------------------------------ Autocomplete

    async def autocomplete(
        self, query: str, session_token: str | None, near: tuple[float, float], limit: int
    ) -> list[Suggestion]:
        lat, lng = near
        body: dict = {
            "input": query,
            "languageCode": LANGUAGE,
            "regionCode": REGION,
            "includedRegionCodes": AUTOCOMPLETE_REGIONS,
            "locationBias": {
                "circle": {"center": {"latitude": lat, "longitude": lng}, "radius": BIAS_RADIUS_M}
            },
        }
        if session_token:
            body["sessionToken"] = _session(session_token)

        payload = await google_client.call(
            "POST", f"{PLACES_URL}/places:autocomplete", field_mask=AUTOCOMPLETE_FIELDS, body=body
        )
        suggestions = []
        for item in payload.get("suggestions") or []:
            prediction = item.get("placePrediction")
            if not prediction:
                continue  # queryPrediction: gợi ý câu tìm kiếm, không phải địa điểm cụ thể
            suggestions.append(
                Suggestion(place_id=prediction["placeId"], description=prediction["text"]["text"], provider=self.name)
            )
        # Google trả tối đa 5 gợi ý và không có tham số giới hạn
        return suggestions[:limit]

    async def place_detail(self, place_id: str, session_token: str | None) -> GeocodeResult:
        if not _URL_SAFE.match(place_id):
            raise _place_not_found()
        params = {"languageCode": LANGUAGE, "regionCode": REGION}
        if session_token:
            # Gửi cùng token của phiên gõ: đây là lời gọi chốt phiên tính tiền
            params["sessionToken"] = _session(session_token)

        try:
            payload = await google_client.call(
                "GET", f"{PLACES_URL}/places/{place_id}", field_mask=DETAIL_FIELDS, params=params
            )
        except ProblemError as exc:
            # ID sai định dạng -> 400 INVALID_ARGUMENT; ID cũ đã bị Google thay -> 404 NOT_FOUND
            if exc.status in (400, 404):
                raise _place_not_found() from exc
            raise

        location = payload.get("location")
        if not location:
            raise _place_not_found()
        return GeocodeResult(
            lat=location["latitude"],
            lng=location["longitude"],
            formatted_address=payload.get("formattedAddress", ""),
            place_id=payload.get("id", place_id),
            provider=self.name,
        )

    # ------------------------------------------------------------------ Geocoding

    async def geocode(self, address: str) -> GeocodeResult:
        return await self._geocode({"address": address})

    async def reverse_geocode(self, lat: float, lng: float) -> GeocodeResult:
        return await self._geocode({"latlng": f"{lat},{lng}"})

    async def _geocode(self, query: dict[str, str]) -> GeocodeResult:
        payload = await google_client.geocode(
            GEOCODE_URL, params={**query, "language": LANGUAGE, "region": REGION}
        )
        results = payload.get("results") or []
        if not results:
            raise ProblemError(404, "Address not found", "Google không tìm thấy địa chỉ nào khớp.")

        top = results[0]
        location = top["geometry"]["location"]
        # Geocoding API và Places API dùng chung hệ place_id, nên ID này dùng được cho Place Detail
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
        body = {
            "origins": [{"waypoint": _waypoint(p)} for p in origins],
            "destinations": [{"waypoint": _waypoint(p)} for p in destinations],
            "travelMode": provider_vehicle(self, vehicle),
            # Không gửi routingPreference: mặc định TRAFFIC_UNAWARE, SKU rẻ nhất
        }
        elements = await google_client.call("POST", ROUTE_MATRIX_URL, field_mask=MATRIX_FIELDS, body=body)
        if not isinstance(elements, list) or not elements:
            raise ProblemError(502, "Upstream error", "Google trả về ma trận rỗng.")

        rows: list[list[Leg | None]] = [[None] * len(destinations) for _ in origins]
        for element in elements:
            if (element.get("status") or {}).get("code") or element.get("condition") != "ROUTE_EXISTS":
                continue
            # JSON của Google bỏ hẳn field có giá trị 0
            rows[element.get("originIndex", 0)][element.get("destinationIndex", 0)] = Leg(
                distance_m=element.get("distanceMeters", 0), duration_s=_seconds(element.get("duration"))
            )
        return rows

    async def route(self, origin: LatLng, destination: LatLng, vehicle: Vehicle) -> Route:
        body = {
            "origin": _waypoint(origin),
            "destination": _waypoint(destination),
            "travelMode": provider_vehicle(self, vehicle),
            "languageCode": LANGUAGE,
            "regionCode": REGION,
        }
        payload = await google_client.call("POST", ROUTES_URL, field_mask=ROUTE_FIELDS, body=body)

        # Không tìm được đường thì Google trả {} (mảng routes rỗng bị bỏ khỏi JSON)
        routes = payload.get("routes") or []
        if not routes or not (routes[0].get("polyline") or {}).get("encodedPolyline"):
            raise ProblemError(
                404, "Route not found", "Không tìm được đường đi giữa hai điểm với phương tiện này."
            )
        top = routes[0]
        return Route(
            distance_m=top.get("distanceMeters", 0),
            duration_s=_seconds(top.get("duration")),
            path=decode_polyline(top["polyline"]["encodedPolyline"]),
        )

    # ------------------------------------------------------------------ Bản đồ nền

    def basemap_problem(self) -> ProblemError | None:
        if settings.google_maptiles_key:
            return None
        return ProblemError(
            503,
            "Map not configured",
            "Chưa có GOOGLE_MAPTILES_KEY trong .env. Bật Map Tiles API, tạo key khoá theo HTTP "
            "referrer trong Google Cloud Console rồi điền vào.",
        )

    async def basemap_style(self, page_url: str) -> dict:
        """Style MapLibre dùng tile ảnh (raster) của Map Tiles API.

        Map Tiles API không có style vector cho MapLibre như Goong, nhưng có tile ảnh chuẩn
        z/x/y: chỉ cần tạo một phiên (session token, sống khoảng 2 tuần, dùng chung cho mọi
        browser được) rồi ghép vào URL tile. Frontend giữ nguyên MapLibre.
        """
        session = await google_client.tiles(
            "POST",
            f"{TILES_URL}/v1/createSession",
            page_url=page_url,
            body={"mapType": "roadmap", "language": "vi-VN", "region": "VN"},
        )
        token = session.get("session")
        if not token:
            raise ProblemError(502, "Upstream error", "Map Tiles API không trả session token.")

        tiles = f"{TILES_URL}/v1/2dtiles/{{z}}/{{x}}/{{y}}?session={token}&key={settings.google_maptiles_key}"
        return {
            "version": 8,
            "name": "google-roadmap",
            "sources": {
                "google-roadmap": {
                    "type": "raster",
                    "tiles": [tiles],
                    "tileSize": session.get("tileWidth", 256),
                    "maxzoom": 22,
                    "attribution": await self._copyright(token, page_url),
                }
            },
            "layers": [
                # Nền cùng màu đất của Google trong lúc tile chưa về (không có lớp này thì đen)
                {"id": "background", "type": "background", "paint": {"background-color": "#e8e4dc"}},
                {"id": "google-roadmap", "type": "raster", "source": "google-roadmap"},
            ],
        }

    async def _copyright(self, token: str, page_url: str) -> str:
        """Dòng bản quyền dữ liệu bản đồ Google bắt buộc hiển thị ("Map data ©2026 Google").

        Chuẩn ra phải hỏi lại theo từng khung nhìn; ở đây hỏi một lần cho khung Việt Nam vì
        dịch vụ chỉ phục vụ trong nước. Hỏi không được thì vẫn hiện bản đồ với dòng mặc định.
        """
        try:
            viewport = await google_client.tiles(
                "GET", f"{TILES_URL}/tile/v1/viewport", page_url=page_url, params={"session": token, **_VN_VIEWPORT}
            )
        except ProblemError:
            return "Map data © Google"
        return viewport.get("copyright") or "Map data © Google"

    def basemap_fallback(self) -> dict | None:
        # Không có style tải sẵn được như Goong: phải có session token do server tạo
        return None

    async def aclose(self) -> None:
        await google_client.client.aclose()
        await google_client.tiles_client.aclose()


def _session(token: str) -> str:
    if not _URL_SAFE.match(token):
        raise ProblemError(
            400, "Invalid request", "'session' chỉ được chứa chữ, số, '-' và '_' (nên dùng UUID v4)."
        )
    return token


def _place_not_found() -> ProblemError:
    return ProblemError(
        404,
        "Place not found",
        "Google không có địa điểm nào với place_id này. place_id của nhà cung cấp khác (vd Goong) "
        "không dùng được ở đây: tìm lại bằng Autocomplete hoặc Geocoding.",
    )
