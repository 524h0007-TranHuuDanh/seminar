"""Chấm điểm tài xế cho một đơn. Hàm thuần, test được không cần Docker.

Mỗi tiêu chí quy về 0..1 (càng cao càng được ưu tiên), rồi lấy trung bình có trọng số theo thang 100.
Trọng số do admin chỉnh; mặc định là lựa chọn của dự án này, các hãng không công bố trọng số của họ.
"""

# Tài xế mới chưa có số liệu: cho mức khá, để vẫn có cơ hội được mời
NEW_RATING = 0.8
NEW_SUCCESS = 0.9
NEW_NOT_CANCELLED = 0.9


def parts(driver: dict, km: float, radius_km: float, fair_minutes: float) -> dict[str, float]:
    finished = driver["completed"] + driver["failed"]
    accepted = finished + driver["cancelled"]
    idle = driver["idle_seconds"]
    return {
        "distance": max(0.0, 1 - km / radius_km),
        "rating": NEW_RATING if driver["rating"] is None else (driver["rating"] - 1) / 4,
        "success": driver["completed"] / finished if finished else NEW_SUCCESS,
        "cancel": 1 - driver["cancelled"] / accepted if accepted else NEW_NOT_CANCELLED,
        # Vừa giao xong thì 0, chờ đủ `fair_minutes` (hoặc chưa giao đơn nào) thì 1
        "fairness": 1.0 if idle is None else min(1.0, max(0.0, idle / (fair_minutes * 60))),
    }


def score(values: dict[str, float], weights: dict[str, float]) -> float:
    total = sum(weights[name] for name in values)
    if total <= 0:
        return 0.0
    return round(100 * sum(values[name] * weights[name] for name in values) / total, 1)


def radii(radius_km: float, max_radius_km: float) -> list[float]:
    """Các nấc tìm tài xế: bán kính thường, rồi gấp đôi dần tới mức tối đa."""
    steps = [radius_km]
    while steps[-1] < max_radius_km:
        steps.append(min(steps[-1] * 2, max_radius_km))
    return steps


def build_queue(candidates: list[dict], settings: dict) -> list[dict]:
    """`candidates` đã có km đường đi. Lấy vài người GẦN NHẤT, rồi xếp lượt mời theo điểm tổng."""
    nearby = sorted(
        (c for c in candidates if c["km"] <= settings["radius_km"]), key=lambda c: c["km"]
    )[: settings["queue_size"]]
    for candidate in nearby:
        values = parts(candidate, candidate["km"], settings["radius_km"], settings["fair_minutes"])
        candidate["parts"] = {name: round(value, 2) for name, value in values.items()}
        candidate["score"] = score(values, settings["weights"])
    return sorted(nearby, key=lambda c: (-c["score"], c["km"]))
