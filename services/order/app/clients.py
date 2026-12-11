"""Gọi sang service khác trong mạng nội bộ."""

import logging
import os

import httpx

from common.errors import ProblemError

MATRIX_URL = os.environ.get("DISTANCE_MATRIX_URL", "http://distance-matrix:8000")
AUTH_URL = os.environ.get("AUTH_URL", "http://auth:8000")
PROMOTION_URL = os.environ.get("PROMOTION_URL", "http://promotion:8000")

http = httpx.AsyncClient(timeout=httpx.Timeout(30.0))


async def call(method: str, url: str, **kwargs) -> dict:
    try:
        response = await http.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        raise ProblemError(503, "Service unavailable", "Một service nội bộ đang không phản hồi.") from exc
    if response.is_success:
        return response.json()
    # Các service đều trả problem+json: giữ nguyên thông báo cho client
    try:
        problem = response.json()
        raise ProblemError(response.status_code, problem["title"], problem["detail"])
    except (ValueError, KeyError, TypeError):
        raise ProblemError(502, "Upstream error", "Service nội bộ trả về lỗi không đọc được.") from None


async def redeem_voucher(code: str, user_id: int, fee_vnd: int, vehicle: str) -> dict:
    """Giữ một lượt voucher; trả về {id, discount_vnd}."""
    body = {"code": code, "user_id": user_id, "fee_vnd": fee_vnd, "vehicle": vehicle}
    return await call("POST", f"{PROMOTION_URL}/internal/redemptions", json=body)


async def release_voucher(redemption_id: int) -> None:
    try:
        await call("DELETE", f"{PROMOTION_URL}/internal/redemptions/{redemption_id}")
    except ProblemError:
        # Việc huỷ đơn đã xong, không làm hỏng nó chỉ vì chưa trả được lượt voucher
        logging.getLogger("order").warning("Chưa trả được lượt voucher %s", redemption_id)
