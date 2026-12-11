import asyncio

from common.cache import TTLCache
from common.maps.providers import provider
from app.schemas import RouteRequest, RouteResponse
from common.schemas import LatLng

_legs = TTLCache(ttl_seconds=600)


async def _leg_path(origin: LatLng, destination: LatLng, vehicle: str) -> list:
    key = (provider.name, vehicle, origin.model_dump_json(), destination.model_dump_json())
    cached = _legs.get(key)
    if cached is None:
        cached = (await provider.route(origin, destination, vehicle)).path
        _legs.set(key, cached)
    return cached


async def route(request: RouteRequest) -> RouteResponse:
    """Hình dạng đường đi qua các điểm, chỉ để vẽ. Phí tính từ Distance Matrix."""
    parts = await asyncio.gather(
        *(_leg_path(a, b, request.vehicle) for a, b in zip(request.stops, request.stops[1:]) if a != b)
    )
    return RouteResponse(path=[p for part in parts for p in part])
