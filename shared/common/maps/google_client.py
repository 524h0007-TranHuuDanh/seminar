"""Chỗ duy nhất trong project được phép nói chuyện với Google Maps Platform (tầng mạng của
adapter `providers/google.py`).

Google có hai kiểu API, gắn key và báo lỗi khác nhau:
- API thế hệ mới (Places API (New), Routes API): key ở header `X-Goog-Api-Key`, bắt buộc
  `X-Goog-FieldMask` (chỉ trả và chỉ tính tiền đúng các field xin), lỗi báo bằng mã HTTP
  kèm body `{"error": {"code", "message", "status", "details"}}`.
- Geocoding API: key ở query string `key`, lỗi báo bằng `status` trong body, thường kèm HTTP 200
  (giống Goong, vì Goong làm theo định dạng này).
"""

from typing import Any

import httpx

from common.maps.config import settings
from common.errors import ProblemError

client = httpx.AsyncClient(timeout=httpx.Timeout(10.0))
# Map Tiles API dùng key riêng (key này tới browser), tách client như Goong
tiles_client = httpx.AsyncClient(timeout=httpx.Timeout(15.0))


def _scrub(text: str) -> str:
    """Xoá key khỏi mọi chuỗi trước khi nó ra tới client (xem goong_client._scrub)."""
    for key in (settings.google_maps_api_key, settings.google_maptiles_key):
        if key:
            text = text.replace(key, "***")
    return text


async def call(
    method: str,
    url: str,
    *,
    field_mask: str,
    params: dict | None = None,
    body: dict | None = None,
) -> Any:
    """Gọi API thế hệ mới (Places API (New), Routes API)."""
    headers = {"X-Goog-Api-Key": settings.google_maps_api_key, "X-Goog-FieldMask": field_mask}
    try:
        response = await client.request(method, url, headers=headers, params=params, json=body)
    except httpx.HTTPError as exc:
        raise ProblemError(504, "Upstream unreachable", _scrub(f"Không gọi được Google: {exc}")) from exc
    if not response.is_success:
        raise _problem_from_error(response, "GOOGLE_MAPS_API_KEY")
    payload = _json(response, "Google")
    # computeRouteMatrix trả một luồng phần tử dạng mảng JSON; lỗi giữa luồng cũng là một
    # phần tử {"error": ...} trong mảng đó
    if isinstance(payload, list) and payload and isinstance(payload[0], dict) and "error" in payload[0]:
        error = payload[0]["error"]
        # HTTP vẫn là 200 vì luồng đã bắt đầu; mã lỗi thật nằm trong phần tử
        raise _problem(int(error.get("code") or 500), error, "GOOGLE_MAPS_API_KEY")
    return payload


def _problem_from_error(response: httpx.Response, key_name: str) -> ProblemError:
    """Body lỗi chuẩn của Google API: {"error": {"code", "message", "status", "details"}}.

    Đo thật: computeRouteMatrix bọc lỗi trong mảng, [{"error": ...}], vì response của nó là
    một luồng phần tử.
    """
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, list):
        payload = payload[0] if payload else None
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        error = {"message": response.text[:300]}
    return _problem(response.status_code, error, key_name)


def _problem(http_status: int, error: dict, key_name: str) -> ProblemError:
    status = error.get("status", "")
    message = _scrub(error.get("message") or "")
    reasons = {detail.get("reason") for detail in error.get("details") or [] if isinstance(detail, dict)}

    if "API_KEY_INVALID" in reasons:
        return ProblemError(502, "Upstream rejected", f"Google từ chối API key — kiểm tra {key_name}.")
    if http_status == 429 or status == "RESOURCE_EXHAUSTED":
        return ProblemError(429, "Quota exceeded", "Vượt quota của Google — kiểm tra Google Cloud Console.")
    if http_status == 404 or status == "NOT_FOUND":
        return ProblemError(404, "Not found", message)
    if http_status == 400 or status == "INVALID_ARGUMENT":
        return ProblemError(400, "Invalid request", f"Google không nhận tham số: {message}")
    # 401/403: key sai quyền, chưa bật API, chưa có billing Maps Platform — lỗi cấu hình phía
    # mình chứ không phải lỗi client
    if http_status < 500:
        return ProblemError(502, "Upstream rejected", f"Google từ chối request: {message}")
    return ProblemError(503, "Upstream error", f"Google trả về HTTP {http_status}: {message}")


# Geocoding API báo lỗi bằng `status` trong body
_GEOCODE_STATUS = {
    "OVER_QUERY_LIMIT": (429, "Quota exceeded", "Vượt quota Geocoding API của Google."),
    "OVER_DAILY_LIMIT": (502, "Upstream rejected", "Google từ chối: key sai, chưa bật billing, hoặc chạm hạn mức ngày."),
    "REQUEST_DENIED": (502, "Upstream rejected", "Google từ chối request — kiểm tra API key và Geocoding API đã bật chưa."),
    "INVALID_REQUEST": (400, "Invalid request", "Tham số gửi lên Google không hợp lệ."),
    "UNKNOWN_ERROR": (503, "Upstream error", "Google gặp lỗi tạm thời, thử lại sau."),
}


async def geocode(url: str, *, params: dict) -> dict:
    """Gọi Geocoding API. Trả payload khi status là OK hoặc ZERO_RESULTS (adapter tự xử lý)."""
    query = {**params, "key": settings.google_maps_api_key}
    try:
        response = await client.get(url, params=query)
    except httpx.HTTPError as exc:
        raise ProblemError(504, "Upstream unreachable", _scrub(f"Không gọi được Google: {exc}")) from exc
    if not response.is_success:
        status = 502 if response.status_code < 500 else 503
        raise ProblemError(status, "Upstream error", _scrub(f"Google trả về HTTP {response.status_code}: {response.text[:300]}"))

    payload = _json(response, "Google")
    status = payload.get("status")
    if status in ("OK", "ZERO_RESULTS"):
        return payload
    http_status, title, detail = _GEOCODE_STATUS.get(
        status, (502, "Upstream error", f"Google trả về status không rõ: {status}")
    )
    raise ProblemError(http_status, title, _scrub(payload.get("error_message") or detail))


async def tiles(method: str, url: str, *, page_url: str, body: dict | None = None, params: dict | None = None) -> dict:
    """Gọi Map Tiles API bằng key bản đồ nền.

    Key này tới browser nên phải khoá theo HTTP referrer trong Google Cloud Console. Request
    từ server không có Referer nên bị chặn — vì vậy gửi kèm đúng địa chỉ trang hiển thị bản đồ.
    """
    query = {**(params or {}), "key": settings.google_maptiles_key}
    try:
        response = await tiles_client.request(method, url, params=query, json=body, headers={"Referer": page_url})
    except httpx.HTTPError as exc:
        raise ProblemError(504, "Upstream unreachable", _scrub(f"Không gọi được Map Tiles API: {exc}")) from exc
    if not response.is_success:
        problem = _problem_from_error(response, "GOOGLE_MAPTILES_KEY")
        if problem.status != 429:
            # Lỗi ở đây gần như luôn là cấu hình key bản đồ, không phải lỗi của client
            problem = ProblemError(502, "Upstream rejected", f"Map Tiles API: {problem.detail}")
        raise problem
    return _json(response, "Map Tiles API")


def _json(response: httpx.Response, source: str) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise ProblemError(502, "Upstream error", f"{source} trả về dữ liệu không phải JSON.") from exc
