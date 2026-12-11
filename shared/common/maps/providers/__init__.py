"""Chọn nhà cung cấp bản đồ theo MAP_PROVIDER trong .env. Đây là chỗ duy nhất biết có
những adapter nào; phần còn lại của service chỉ dùng `provider`.

Thêm nhà cung cấp mới: viết một adapter theo `base.MapProvider` rồi thêm một nhánh ở đây.
"""

from common.maps.config import settings
from common.maps.providers.base import MapProvider


def _create() -> MapProvider:
    # Import muộn: chỉ adapter đang dùng mới tạo HTTP client của nó
    if settings.map_provider == "google":
        from common.maps.providers.google import GoogleProvider

        return GoogleProvider()
    from common.maps.providers.goong import GoongProvider

    return GoongProvider()


provider: MapProvider = _create()
