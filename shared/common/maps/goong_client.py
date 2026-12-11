"""Chỗ duy nhất trong project được phép nói chuyện với Goong (tầng mạng của adapter
`providers/goong.py`).

Goong nhận `api_key` qua query string ở mọi endpoint, nên key dễ lọt vào log hoặc vào
message lỗi trả về browser. Xem `_scrub`.
"""

import httpx

from common.maps.config import settings
from common.errors import ProblemError

BASE_URL = "https://rsapi.goong.io"

client = httpx.AsyncClient(base_url=BASE_URL, timeout=httpx.Timeout(10.0))
# Bản đồ nền ở host khác (tiles.goong.io) và dùng Maptiles key, xem get_map_json
map_client = httpx.AsyncClient(timeout=httpx.Timeout(15.0))


def _scrub(text: str) -> str:
    """Xoá API key khỏi mọi chuỗi trước khi nó ra tới client.

    URL đầy đủ có chứa key, và httpx nhét URL vào message của exception. Bê nguyên message
    đó vào response là key lộ ra browser — đúng thứ cái BFF này sinh ra để ngăn.
    """
    for key in (settings.goong_api_key, settings.goong_maptiles_key):
        if key:
            text = text.replace(key, "***")
    return text


def _parse_object(response: httpx.Response) -> dict | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _json_object(response: httpx.Response, source: str) -> dict:
    """Body phải là JSON object. Goong lỗi gateway có khi trả HTML kèm HTTP 200."""
    payload = _parse_object(response)
    if payload is None:
        raise ProblemError(502, "Upstream error", f"{source} trả về dữ liệu không phải JSON.")
    return payload


async def get_json(path: str, *, params: dict) -> dict:
    query = {**params, "api_key": settings.goong_api_key}
    try:
        response = await client.get(path, params=query)
    except httpx.HTTPError as exc:
        raise ProblemError(504, "Upstream unreachable", _scrub(f"Không gọi được Goong: {exc}")) from exc

    _raise_for_upstream_status(response)
    return _json_object(response, "Goong")


async def get_map_json(url: str, *, page_url: str, add_key: bool = True) -> dict:
    """Tải style/TileJSON của bản đồ nền Goong.

    Maptiles key bị khoá theo URL trong dashboard Goong, và Goong kiểm tra bằng header
    `Referer`. Request từ server không có Referer nên bị 403 — vì vậy gửi kèm đúng địa chỉ
    trang đang hiển thị bản đồ (`page_url`), cũng là địa chỉ browser sẽ gửi.
    """
    params = {"api_key": settings.goong_maptiles_key} if add_key else None
    try:
        response = await map_client.get(url, params=params, headers={"Referer": page_url})
    except httpx.HTTPError as exc:
        detail = _scrub(f"Không tải được bản đồ Goong: {exc}")
        raise ProblemError(504, "Upstream unreachable", detail) from exc
    if not response.is_success:
        raise ProblemError(502, "Upstream error", f"Máy chủ bản đồ Goong trả về HTTP {response.status_code}.")
    return _json_object(response, "Máy chủ bản đồ Goong")


def _raise_for_upstream_status(response: httpx.Response) -> None:
    if response.is_success:
        return
    # Place/Detail với place_id sai trả HTTP 400 kèm {"status": "NOT_FOUND"}. Đó là lỗi
    # nghiệp vụ chứ không phải upstream hỏng, nên nhường cho raise_for_payload_status map
    # thành 404 thay vì gói cả body thô vào một cái 502 "Upstream error".
    payload = _parse_object(response)
    if response.status_code < 500 and payload and payload.get("status") not in (None, "OK"):
        return
    # 401/403 từ Goong = key sai hoặc hết quota, tức lỗi cấu hình phía mình chứ không phải lỗi client
    status = 502 if response.status_code < 500 else 503
    raise ProblemError(
        status,
        "Upstream error",
        _scrub(f"Goong trả về HTTP {response.status_code}: {response.text[:300]}"),
    )


def is_no_match(payload: dict) -> bool:
    """Không có kết quả nào khớp. Goong báo bằng NOT_FOUND (kể cả kèm HTTP 400), không phải
    ZERO_RESULTS như Google, nhưng vẫn nhận cả hai cho chắc."""
    return payload.get("status") in ("NOT_FOUND", "ZERO_RESULTS")


def raise_for_payload_status(payload: dict) -> None:
    """Goong báo lỗi nghiệp vụ bằng `status` trong body, thường kèm HTTP 200."""
    status = payload.get("status")
    if status in (None, "OK"):
        return
    mapped = {
        "ZERO_RESULTS": (404, "Not found", "Goong không tìm thấy kết quả nào khớp."),
        "NOT_FOUND": (404, "Not found", "Goong không tìm thấy kết quả nào khớp."),
        "OVER_QUERY_LIMIT": (429, "Quota exceeded", "Vượt quota của Goong — kiểm tra dashboard."),
        "REQUEST_DENIED": (502, "Upstream rejected", "Goong từ chối request — kiểm tra API key."),
        "INVALID_REQUEST": (400, "Invalid request", "Tham số gửi lên Goong không hợp lệ."),
    }
    http_status, title, detail = mapped.get(
        status, (502, "Upstream error", f"Goong trả về status không rõ: {status}")
    )
    raise ProblemError(http_status, title, _scrub(payload.get("error_message") or detail))
