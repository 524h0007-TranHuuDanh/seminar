"""Bảng giá từng loại xe. Sửa số ở đây là đổi giá cả app.

Phí = chi phí phương tiện (đã gồm `included_km`) + km vượt x `per_km` + phụ phí mỗi điểm giao thêm,
làm tròn đến nghìn đồng.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Tariff:
    name: str
    capacity: str
    base_vnd: int
    included_km: float
    per_km_vnd: int
    extra_stop_vnd: int


TARIFFS: dict[str, Tariff] = {
    "bike": Tariff("Xe máy", "Tối đa 30 kg", 15_000, 2, 5_000, 5_000),
    "car": Tariff("Ô tô", "Tối đa 200 kg", 35_000, 2, 12_000, 10_000),
    "truck": Tariff("Xe tải", "Tối đa 500 kg", 120_000, 4, 17_000, 20_000),
}


def _round_thousand(value: float) -> int:
    return int((value + 500) // 1000) * 1000


def price(vehicle: str, distance_km: float, drops: int) -> dict:
    tariff = TARIFFS[vehicle]
    distance_fee = _round_thousand(max(0.0, distance_km - tariff.included_km) * tariff.per_km_vnd)
    stop_fee = tariff.extra_stop_vnd * (drops - 1)
    return {
        "base_fee_vnd": tariff.base_vnd,
        "distance_fee_vnd": distance_fee,
        "stop_fee_vnd": stop_fee,
        "fee_vnd": tariff.base_vnd + distance_fee + stop_fee,
    }
