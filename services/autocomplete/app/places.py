from common.cache import TTLCache
from common.maps.config import settings
from common.errors import ProblemError
from common.maps.providers import provider
from common.schemas import GeocodeResult, Suggestion

_suggestions = TTLCache(ttl_seconds=600)
# place_id là định danh ổn định, toạ độ của nó hầu như không đổi
_details = TTLCache(ttl_seconds=86400)


async def autocomplete(
    query: str,
    session_token: str | None = None,
    near: tuple[float, float] | None = None,
) -> list[Suggestion]:
    """`near` = điểm người dùng đang nhìn trên bản đồ, để ưu tiên gợi ý gần đó."""
    lat, lng = near or (settings.bias_lat, settings.bias_lng)
    # Làm tròn ~1 km: kéo bản đồ một chút vẫn dùng lại được kết quả đã cache.
    # Có tên nhà cung cấp trong khoá: place_id của nhà này vô nghĩa với nhà kia.
    cache_key = (provider.name, " ".join(query.lower().split()), round(lat, 2), round(lng, 2))
    cached = _suggestions.get(cache_key)
    if cached is not None:
        return cached

    suggestions = await provider.autocomplete(query, session_token, (lat, lng), settings.suggestion_limit)
    _suggestions.set(cache_key, suggestions)
    return suggestions


async def detail(
    place_id: str, session_token: str | None = None, place_provider: str | None = None
) -> GeocodeResult:
    """place_id -> toạ độ của đúng địa điểm người dùng đã chọn.

    Geocoding phải đoán lại từ chuỗi text nên có thể rơi vào một địa điểm khác cùng tên.
    place_id trỏ thẳng tới một địa điểm, không phải đoán.
    """
    if place_provider and place_provider != provider.name:
        # Client còn giữ place_id từ trước khi service đổi nhà cung cấp. Gửi lên nhà cung cấp
        # mới chỉ nhận về "không tìm thấy" khó hiểu; báo thẳng lý do và cách sửa.
        raise ProblemError(
            409,
            "Place ID from another provider",
            f"place_id này do {place_provider} cấp, nhưng service đang dùng {provider.name}. "
            "place_id không dùng lẫn giữa các nhà cung cấp: tìm lại địa chỉ bằng Autocomplete hoặc Geocoding.",
        )

    cache_key = (provider.name, place_id)
    # Có session token nghĩa là lời gọi này chốt một phiên Autocomplete. Với nhà cung cấp chỉ
    # chốt phiên khi thật sự nhận được Place Detail (Google), trả từ cache sẽ bỏ lửng phiên và
    # mọi lần gõ trước đó bị tính tiền lẻ — đắt hơn một lần Place Detail.
    if not (session_token and provider.detail_closes_session):
        cached = _details.get(cache_key)
        if cached is not None:
            return cached

    place = await provider.place_detail(place_id, session_token)
    _details.set(cache_key, place)
    return place
