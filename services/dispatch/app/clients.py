"""Gọi sang service khác trong mạng nội bộ."""

import os

import httpx

from common.errors import ProblemError

AUTH_URL = os.environ.get("AUTH_URL", "http://auth:8000")
ORDER_URL = os.environ.get("ORDER_URL", "http://order:8000")
MATRIX_URL = os.environ.get("DISTANCE_MATRIX_URL", "http://distance-matrix:8000")
GEOCODING_URL = os.environ.get("GEOCODING_URL", "http://geocoding:8000")

http = httpx.AsyncClient(timeout=httpx.Timeout(30.0))


async def call(method: str, url: str, **kwargs):
    try:
        response = await http.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        raise ProblemError(503, "Service unavailable", "Một service nội bộ đang không phản hồi.") from exc
    if response.is_success:
        return response.json()
    try:
        problem = response.json()
        raise ProblemError(response.status_code, problem["title"], problem["detail"])
    except (ValueError, KeyError, TypeError):
        raise ProblemError(502, "Upstream error", "Service nội bộ trả về lỗi không đọc được.") from None


async def drivers() -> list[dict]:
    return await call("GET", f"{AUTH_URL}/internal/drivers")


async def order_state(driver_ids: list[int]) -> dict:
    return await call("POST", f"{ORDER_URL}/internal/dispatch", json={"driver_ids": driver_ids})


async def road_distances(origins: list[tuple], target: tuple, vehicle: str) -> tuple[list, dict]:
    """Ma trận N x 1: từ từng tài xế tới điểm lấy hàng."""
    pairs = [[list(origin), list(target)] for origin in origins]
    data = await call("POST", f"{MATRIX_URL}/legs", json={"vehicle": vehicle, "pairs": pairs})
    return data["legs"], {key: data[key] for key in ("requests", "elements", "cached")}
