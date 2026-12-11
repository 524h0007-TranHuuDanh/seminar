"""Cấu hình của các service bản đồ. Chỉ những service này được cấp API key."""

from typing import Literal

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    map_provider: Literal["goong", "google"] = "goong"

    # REST key chỉ nằm ở server; Maptiles key CÓ đi tới browser (khoá URL ở dashboard)
    goong_api_key: str = ""
    goong_maptiles_key: str = ""
    google_maps_api_key: str = ""
    google_maptiles_key: str = ""

    # Điểm ưu tiên gợi ý Autocomplete khi frontend không gửi vị trí: trung tâm TP.HCM.
    # Chỉ ưu tiên xếp hạng, KHÔNG gửi `radius`: có radius thì Goong lọc cứng trong bán kính.
    bias_lat: float = 10.7769
    bias_lng: float = 106.7009
    suggestion_limit: int = 6


settings = Settings()

if settings.map_provider == "goong" and not settings.goong_api_key:
    raise RuntimeError("Thiếu GOONG_API_KEY. Copy .env.example thành .env rồi điền key.")
if settings.map_provider == "google" and not settings.google_maps_api_key:
    raise RuntimeError("MAP_PROVIDER=google nhưng thiếu GOOGLE_MAPS_API_KEY trong .env.")
