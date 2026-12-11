"""Báo giá một chuyến giao nhiều điểm cho mọi loại xe.

Thứ tự giao được tối ưu MỘT lần theo ma trận xe máy (n x n ô). Các xe còn lại chỉ hỏi đúng
n chặng của thứ tự đó, thay vì thêm một ma trận n x n cho mỗi xe.
"""

from app import matrix
from app.optimizer import best_order
from app.pricing import TARIFFS, price
from app.schemas import MatrixStats, QuoteRequest, QuoteResponse, VehicleQuote
from common.errors import ProblemError

REFERENCE_VEHICLE = "bike"
NO_ROUTE = "Không có đường đi giữa các điểm bằng loại xe này."


def _path_pairs(points: list, order: list[int]) -> list:
    path = [points[0], *(points[i + 1] for i in order)]
    return list(zip(path, path[1:]))


async def quote(request: QuoteRequest) -> QuoteResponse:
    points = [matrix.point(request.pickup), *(matrix.point(d) for d in request.drops)]
    drops = len(request.drops)
    stats = matrix.Stats()
    order = list(range(drops))
    saved_km = 0.0

    if request.optimize and drops > 1:
        # Hàng: mọi điểm; cột: chỉ điểm giao (không bao giờ đi ngược về điểm lấy hàng)
        pairs = [(a, b) for i, a in enumerate(points) for j, b in enumerate(points) if j > 0 and i != j]
        table = await matrix.legs(pairs, REFERENCE_VEHICLE, stats)

        def distance(a, b) -> float:
            if a == b:
                return 0.0
            leg = table.get((a, b))
            return leg.distance_m if leg else float("inf")

        def total(candidate: list[int]) -> float:
            return sum(distance(a, b) for a, b in _path_pairs(points, candidate))

        best = best_order([[distance(a, b) for b in points] for a in points])
        entered_m, best_m = total(order), total(best)
        # Bằng nhau thì giữ nguyên thứ tự người dùng nhập
        if best_m < entered_m:
            order = best
            if entered_m != float("inf"):
                saved_km = round((entered_m - best_m) / 1000, 1)

    path = _path_pairs(points, order)
    vehicles = []
    for vehicle, tariff in TARIFFS.items():
        info = {"vehicle": vehicle, "name": tariff.name, "capacity": tariff.capacity}
        try:
            table = await matrix.legs(path, vehicle, stats)
        except ProblemError as exc:
            # Xe tham chiếu hỏng là hỏng cả báo giá; xe khác hỏng thì chỉ khoá xe đó
            if vehicle == REFERENCE_VEHICLE:
                raise
            vehicles.append(VehicleQuote(**info, available=False, reason=exc.detail))
            continue
        route = [table[pair] for pair in path]
        if any(leg is None for leg in route):
            vehicles.append(VehicleQuote(**info, available=False, reason=NO_ROUTE))
            continue
        distance_km = sum(leg.distance_m for leg in route) / 1000
        vehicles.append(
            VehicleQuote(
                **info,
                available=True,
                distance_km=round(distance_km, 1),
                duration_min=round(sum(leg.duration_s for leg in route) / 60),
                **price(vehicle, distance_km, drops),
            )
        )

    return QuoteResponse(order=order, saved_km=saved_km, vehicles=vehicles, matrix=MatrixStats(**vars(stats)))
