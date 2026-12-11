"""distance-matrix-service: quãng đường và thời gian giữa các cặp điểm, tiết kiệm quota.

Nhà cung cấp tính tiền theo SỐ Ô của ma trận. Nên service này chỉ hỏi đúng cặp được yêu cầu,
cache theo từng cặp (10 phút), và gom các cặp còn thiếu thành ít request nhất.

Chỉ service khác gọi (gateway không mở đường tới đây).
"""

import asyncio

from pydantic import BaseModel, Field

from app.batching import Pair, Point, plan_batches
from common.cache import TTLCache
from common.maps.app import create_map_app
from common.maps.providers import provider
from common.schemas import LatLng, Vehicle

app = create_map_app("distance-matrix-service")

_pairs = TTLCache(ttl_seconds=600, max_items=20_000)
# Cặp không có đường đi cũng được cache, để không trả tiền hỏi lại
_NO_ROUTE = ()
_limit = asyncio.Semaphore(4)


class LegsRequest(BaseModel):
    vehicle: Vehicle
    pairs: list[tuple[Point, Point]] = Field(max_length=200)


class LegsResponse(BaseModel):
    # Cùng thứ tự với `pairs`: [mét, giây], hoặc null nếu không có đường
    legs: list[tuple[float, float] | None]
    requests: int
    elements: int
    cached: int


@app.post("/legs", response_model=LegsResponse)
async def legs(body: LegsRequest):
    found: dict[Pair, tuple] = {}
    missing: list[Pair] = []
    stats = {"requests": 0, "elements": 0, "cached": 0}
    for pair in dict.fromkeys(body.pairs):
        if pair[0] == pair[1]:
            found[pair] = (0, 0)
        elif (cached := _pairs.get((provider.name, body.vehicle, pair))) is not None:
            found[pair] = cached
            stats["cached"] += 1
        else:
            missing.append(pair)

    async def fetch(origins: list[Point], destinations: list[Point]) -> None:
        async with _limit:
            rows = await provider.matrix(
                [LatLng(lat=a, lng=b) for a, b in origins],
                [LatLng(lat=a, lng=b) for a, b in destinations],
                body.vehicle,
            )
        stats["requests"] += 1
        stats["elements"] += len(origins) * len(destinations)
        for origin, row in zip(origins, rows, strict=True):
            for destination, leg in zip(destinations, row, strict=True):
                if origin == destination:
                    continue
                value = (leg.distance_m, leg.duration_s) if leg else _NO_ROUTE
                _pairs.set((provider.name, body.vehicle, (origin, destination)), value)
                found[origin, destination] = value

    await asyncio.gather(*(fetch(o, d) for o, d in plan_batches(missing)))
    return LegsResponse(legs=[found[pair] or None for pair in body.pairs], **stats)
