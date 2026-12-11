"""Style bản đồ nền, chuẩn bị sẵn ở server để bản đồ hiện nhanh hơn.

Cách dựng style là việc của từng adapter (Goong: style vector có sẵn, nhúng TileJSON vào;
Google: tile ảnh của Map Tiles API). Ở đây chỉ giữ kết quả trong bộ nhớ, để mỗi trang chỉ
phải dựng một lần.
"""

import asyncio

from common.cache import TTLCache
from common.maps.providers import provider

# Style gần như không đổi; giữ nửa ngày, mỗi địa chỉ trang một bản (khoá URL xét theo trang).
# Nửa ngày cũng ngắn hơn hạn 2 tuần của session token Map Tiles API (Google).
_styles = TTLCache(ttl_seconds=12 * 3600, max_items=8)
_lock = asyncio.Lock()


async def style(page_url: str) -> dict:
    cached = _styles.get(page_url)
    if cached is not None:
        return cached
    # Nhiều tab mở cùng lúc lúc server vừa khởi động: chỉ một request đi tải style
    async with _lock:
        cached = _styles.get(page_url)
        if cached is not None:
            return cached
        prepared = await provider.basemap_style(page_url)
        _styles.set(page_url, prepared)
        return prepared
