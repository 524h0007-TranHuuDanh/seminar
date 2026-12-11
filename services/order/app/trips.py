"""Gom nhiều đơn (của nhiều khách) đang nhận thành MỘT tuyến.

Mỗi việc là một điểm lấy hoặc một điểm giao còn lại. Tìm thứ tự làm mọi việc sao cho tổng quãng
đường (ít tốn xăng) hoặc tổng thời gian (nhanh nhất) nhỏ nhất, với ràng buộc: lấy hàng của đơn
nào rồi mới giao được đơn đó. Tối đa 3 điểm lấy + 8 điểm giao, nên giải chính xác được.

Thứ tự tính ra được lưu vào driver_plans để tracking-service biết tài xế đang đi tới đâu.
"""

from psycopg.types.json import Jsonb

from app import matrix, orders
from app.optimizer import best_order
from app.schemas import MatrixStats, PickupDistance, PickupDistances, TripPlan, TripStep
from common import database
from common.errors import ProblemError
from common.schemas import LatLng


def _last_position(driver_id: int) -> LatLng | None:
    with database.connect() as db:
        row = db.execute("SELECT lat, lng FROM driver_positions WHERE driver_id = %s", (driver_id,)).fetchone()
    return LatLng(**row) if row else None


def _pending(driver_id: int) -> tuple[list[TripStep], list[int]]:
    """Việc còn lại, và với mỗi việc: bitmask các việc phải làm trước nó."""
    steps: list[TripStep] = []
    requires: list[int] = []
    # Thứ tự trong `steps` cũng là cách chạy "từng đơn một", dùng làm mốc so sánh
    for order in orders.active_orders(driver_id):
        closed = {*order.done, *(f.stop for f in order.failed)}
        pending = [0] if order.status == "accepted" else []
        pending += [i for i in range(1, len(order.stops)) if i not in closed]
        before = 0  # các việc của đơn này phải xong trước
        for index in pending:
            requires.append(before)
            if index == 0 or order.keep_order:
                before |= 1 << len(steps)
            steps.append(TripStep(**order.stops[index].model_dump(), order_id=order.id, stop=index))
    return steps, requires


def _save(driver: dict, mode: str, steps: list[TripStep]) -> None:
    with database.connect() as db:
        db.execute(
            "INSERT INTO driver_plans (driver_id, vehicle, mode, steps) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (driver_id) DO UPDATE SET vehicle = EXCLUDED.vehicle, mode = EXCLUDED.mode, "
            "steps = EXCLUDED.steps",
            (driver["id"], driver["vehicle"], mode, Jsonb([s.model_dump() for s in steps])),
        )
        # Hết việc thì chuyến sau phải xem và chấp nhận lộ trình lại
        if not steps:
            db.execute("UPDATE driver_plans SET started = FALSE WHERE driver_id = %s", (driver["id"],))


async def plan(driver: dict, mode: str) -> TripPlan:
    steps, requires = _pending(driver["id"])
    start = _last_position(driver["id"])
    if not steps:
        _save(driver, mode, [])
        return TripPlan(
            mode=mode, start=start, steps=[], distance_km=0, duration_min=0, saved_km=0, saved_min=0
        )

    points = [matrix.point(start) if start else None, *(matrix.point(s) for s in steps)]

    def needed(i: int, j: int) -> bool:
        # Không đi tới điểm xuất phát, không đi từ i tới một việc bắt buộc làm trước i
        return j > 0 and i != j and points[i] is not None and not (i > 0 and requires[i - 1] >> (j - 1) & 1)

    size = len(points)
    pairs = [(points[i], points[j]) for i in range(size) for j in range(size) if needed(i, j)]
    table = await matrix.legs(pairs, driver["vehicle"], matrix.Stats())

    def measure(i: int, j: int, field: str) -> float:
        # Chuyến chưa bắt đầu thì điểm đầu tiên ở đâu cũng được
        if points[i] is None or points[i] == points[j]:
            return 0.0
        leg = table.get((points[i], points[j]))
        return getattr(leg, field) if leg else float("inf")

    field = "distance_m" if mode == "distance" else "duration_s"
    cost = [[measure(i, j, field) if needed(i, j) else float("inf") for j in range(size)] for i in range(size)]
    if start is None:
        cost[0] = [0.0] * size
    best = best_order(cost, requires)

    def total(sequence: list[int], what: str) -> float:
        path = [0, *(i + 1 for i in sequence)]
        return sum(measure(a, b, what) for a, b in zip(path, path[1:]))

    one_by_one = list(range(len(steps)))
    meters, seconds = total(best, "distance_m"), total(best, "duration_s")
    if meters == float("inf"):
        raise ProblemError(409, "No route", "Có điểm không đi được bằng loại xe của bạn.")
    base_m, base_s = total(one_by_one, "distance_m"), total(one_by_one, "duration_s")
    ordered = [steps[i] for i in best]
    _save(driver, mode, ordered)
    return TripPlan(
        mode=mode,
        start=start,
        steps=ordered,
        distance_km=round(meters / 1000, 1),
        duration_min=round(seconds / 60),
        saved_km=0 if base_m == float("inf") else round((base_m - meters) / 1000, 1),
        saved_min=0 if base_s == float("inf") else round((base_s - seconds) / 60),
    )


async def replan(driver_id: int) -> None:
    """Gọi sau mỗi lần các đơn của tài xế thay đổi."""
    with database.connect() as db:
        row = db.execute("SELECT vehicle, mode FROM driver_plans WHERE driver_id = %s", (driver_id,)).fetchone()
    if not row:
        return
    driver = {"id": driver_id, "vehicle": row["vehicle"]}
    try:
        await plan(driver, row["mode"])
    except ProblemError:
        # Không tối ưu được (Distance Matrix lỗi...): xe vẫn chạy theo thứ tự nhận đơn
        _save(driver, row["mode"], _pending(driver_id)[0])


async def start(driver: dict) -> None:
    """Sau khi nhận đơn: tài xế chưa có dòng driver_plans thì tạo, rồi tính tuyến."""
    with database.connect() as db:
        db.execute(
            "INSERT INTO driver_plans (driver_id, vehicle) VALUES (%s, %s) "
            "ON CONFLICT (driver_id) DO UPDATE SET vehicle = EXCLUDED.vehicle",
            (driver["id"], driver["vehicle"]),
        )
    await replan(driver["id"])


async def pickup_distances(driver: dict) -> PickupDistances:
    """Từ chỗ tài xế tới điểm lấy của từng đơn đang chờ: một ma trận 1 x n."""
    stats = matrix.Stats()
    here = _last_position(driver["id"])
    waiting = orders.available_orders(driver)
    distances = []
    if here and waiting:
        pairs = [(matrix.point(here), matrix.point(order.stops[0])) for order in waiting]
        table = await matrix.legs(list(dict.fromkeys(pairs)), driver["vehicle"], stats)
        for order, pair in zip(waiting, pairs):
            leg = table.get(pair)
            if leg:
                distances.append(
                    PickupDistance(
                        order_id=order.id,
                        distance_km=round(leg.distance_m / 1000, 1),
                        duration_min=round(leg.duration_s / 60),
                    )
                )
    return PickupDistances(distances=distances, matrix=MatrixStats(**vars(stats)))


def journeys() -> list[dict]:
    """Mỗi tài xế đang bận: việc tiếp theo còn hiệu lực và vị trí hoàn thành gần nhất."""
    with database.connect() as db:
        rows = db.execute(
            "SELECT p.*, COALESCE(d.behavior, 'manual') <> 'manual' AS auto FROM driver_plans p "
            "LEFT JOIN drivers d USING (driver_id) WHERE p.started AND p.steps <> '[]'::jsonb"
        ).fetchall()
    result = []
    for row in rows:
        # Đối chiếu với trạng thái đơn hiện tại, phòng khi tuyến đã lưu bị cũ
        pending = {(s.order_id, s.stop) for s in _pending(row["driver_id"])[0]}
        target = next((s for s in row["steps"] if (s["order_id"], s["stop"]) in pending), None)
        if not target:
            continue
        start = _last_position(row["driver_id"])
        result.append(
            {
                "driver_id": row["driver_id"],
                "vehicle": row["vehicle"],
                "start": start.model_dump() if start else None,
                "target": target,
                # Tài xế giả lập tự xác nhận lấy/giao khi xe tới
                "auto": row["auto"],
            }
        )
    return result
