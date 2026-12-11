from common.cache import TTLCache
from common.maps.providers import provider
from common.schemas import GeocodeResult

_results = TTLCache(ttl_seconds=86400)


async def geocode(address: str) -> GeocodeResult:
    cache_key = (provider.name, "address", address)
    cached = _results.get(cache_key)
    if cached is not None:
        return cached
    result = await provider.geocode(address)
    _results.set(cache_key, result)
    return result


async def reverse_geocode(lat: float, lng: float) -> GeocodeResult:
    cache_key = (provider.name, "latlng", lat, lng)
    cached = _results.get(cache_key)
    if cached is not None:
        return cached
    result = await provider.reverse_geocode(lat, lng)
    _results.set(cache_key, result)
    return result
