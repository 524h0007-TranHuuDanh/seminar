"""Client của distance-matrix-service."""

from dataclasses import dataclass

from app import clients
from common.schemas import LatLng

Point = tuple[float, float]


@dataclass(frozen=True)
class Leg:
    distance_m: float
    duration_s: float


@dataclass
class Stats:
    requests: int = 0
    elements: int = 0
    cached: int = 0


def point(location: LatLng) -> Point:
    # 5 chữ số thập phân ~ 1 m: đủ chính xác, và hai lần chọn cùng chỗ dùng chung cache
    return (round(location.lat, 5), round(location.lng, 5))


async def legs(pairs: list[tuple[Point, Point]], vehicle: str, stats: Stats) -> dict:
    """Quãng đường cho từng cặp; None nếu không có đường."""
    if not pairs:
        return {}
    data = await clients.call("POST", f"{clients.MATRIX_URL}/legs", json={"vehicle": vehicle, "pairs": pairs})
    for field in ("requests", "elements", "cached"):
        setattr(stats, field, getattr(stats, field) + data[field])
    return {pair: Leg(*leg) if leg else None for pair, leg in zip(pairs, data["legs"], strict=True)}
