"""Cache trong bộ nhớ, có hạn dùng, cho kết quả gọi Goong.

Gõ lại cùng một địa chỉ, chọn lại cùng một điểm, đổi xe qua lại rồi đổi về: những lời
gọi này trả về y hệt lần trước. Cache ở đây vừa nhanh hơn (không phải chờ Goong ~300-1000ms)
vừa đỡ tốn quota. Mỗi process một cache riêng, restart là mất — đủ cho một service demo;
chạy nhiều instance thì chuyển sang Redis (docs/ARCHITECTURE.md §6.1).
"""

import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    def __init__(self, ttl_seconds: float, max_items: int = 1024):
        self.ttl = ttl_seconds
        self.max_items = max_items
        self._items: OrderedDict[Any, tuple[float, Any]] = OrderedDict()

    def get(self, key):
        entry = self._items.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at < time.monotonic():
            del self._items[key]
            return None
        self._items.move_to_end(key)
        return value

    def set(self, key, value) -> None:
        self._items[key] = (time.monotonic() + self.ttl, value)
        self._items.move_to_end(key)
        # Bỏ mục ít được dùng nhất khi đầy, để bộ nhớ không phình mãi
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)
