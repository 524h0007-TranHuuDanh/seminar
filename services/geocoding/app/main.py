"""geocoding-service: địa chỉ <-> toạ độ."""

from app import geocoding
from common.errors import ProblemError
from common.maps.app import create_map_app
from common.schemas import GeocodeResult

app = create_map_app("geocoding-service")


@app.get("/api/geocode", response_model=GeocodeResult)
async def geocode(address: str | None = None, latlng: str | None = None):
    """Địa chỉ text -> toạ độ. Truyền `latlng` để làm chiều ngược lại (bấm lên bản đồ)."""
    if bool(address) == bool(latlng):
        raise ProblemError(400, "Invalid request", "Truyền đúng một trong hai: 'address' hoặc 'latlng'.")
    if address:
        return await geocoding.geocode(address)
    return await geocoding.reverse_geocode(*_parse_latlng(latlng))


def _parse_latlng(value: str) -> tuple[float, float]:
    try:
        lat, lng = (float(part) for part in value.split(","))
    except ValueError:
        lat = lng = float("nan")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ProblemError(400, "Invalid request", "'latlng' phải có dạng 'lat,lng', ví dụ '10.77,106.69'.")
    return lat, lng
