"""Phần của order-service dành cho dispatch-service: tình trạng tài xế, đơn đang chờ, lời mời.

order-service giữ đơn và trạng thái tài xế; dispatch-service chỉ đọc qua đây rồi quyết định mời ai.
"""

from app import clients, orders, trips
from app.pricing import TARIFFS
from app.schemas import BotAction, DriverCard, DriverSettings, Offer, Review
from common import database
from common.errors import ProblemError

_OFFER_MESSAGE = "Đang mời tài xế phù hợp gần điểm lấy hàng nhận đơn."
_STATS = ("base_completed", "base_failed", "base_cancelled", "base_rating", "base_rating_count")
_DEFAULTS = {
    "online": True, "behavior": "manual", "base_completed": 0, "base_failed": 0, "base_cancelled": 0,
    "base_rating": None, "base_rating_count": 0,
}


def _drivers(db, ids: list[int]) -> dict[int, dict]:
    """Tình trạng hiện tại của từng tài xế, kể cả người chưa từng làm gì."""
    rows = {r["driver_id"]: r for r in db.execute(
        "SELECT *, EXTRACT(EPOCH FROM now() - last_finished_at)::int AS idle_seconds "
        "FROM drivers WHERE driver_id = ANY(%s)", (ids,)
    )}
    places = {r["driver_id"]: r for r in db.execute(
        "SELECT driver_id, lat, lng, address FROM driver_positions WHERE driver_id = ANY(%s)", (ids,)
    )}
    loads = {r["driver_id"]: r for r in db.execute(
        "SELECT driver_id, "
        "COUNT(*) FILTER (WHERE status IN ('accepted', 'delivering')) AS active_orders, "
        "COALESCE(SUM(jsonb_array_length(stops) - 1) FILTER (WHERE status IN ('accepted', 'delivering')), 0) "
        "AS active_drops, "
        "COUNT(*) FILTER (WHERE status = 'completed') AS completed, "
        "COUNT(*) FILTER (WHERE status = 'failed') AS failed "
        "FROM orders WHERE driver_id = ANY(%s) GROUP BY driver_id", (ids,)
    )}
    released = {r["driver_id"]: r["count"] for r in db.execute(
        "SELECT driver_id, COUNT(*) AS count FROM order_rejections "
        "WHERE kind = 'release' AND driver_id = ANY(%s) GROUP BY driver_id", (ids,)
    )}
    started = {r["driver_id"] for r in db.execute(
        "SELECT driver_id FROM driver_plans WHERE started AND driver_id = ANY(%s)", (ids,)
    )}
    ratings = orders._ratings(db, ids)

    result = {}
    for driver_id in ids:
        row = rows.get(driver_id, _DEFAULTS)
        load = loads.get(driver_id, {})
        place = places.get(driver_id)
        average, count = ratings.get(driver_id, (None, 0))
        result[driver_id] = {
            **{key: row[key] for key in _DEFAULTS},
            "location": {k: place[k] for k in ("lat", "lng", "address")} if place else None,
            "started": driver_id in started,
            "active_orders": load.get("active_orders", 0),
            "active_drops": load.get("active_drops", 0),
            "completed": row["base_completed"] + load.get("completed", 0),
            "failed": row["base_failed"] + load.get("failed", 0),
            "cancelled": row["base_cancelled"] + released.get(driver_id, 0),
            "rating": average,
            "rating_count": count,
            "idle_seconds": row.get("idle_seconds"),
        }
    return result


def state(driver_ids: list[int]) -> dict:
    with database.connect() as db:
        waiting = db.execute(
            "SELECT o.id, o.vehicle, o.stops, o.offered_driver_id, "
            "EXTRACT(EPOCH FROM o.offer_expires_at - now())::float AS offer_seconds, "
            "ARRAY(SELECT r.driver_id FROM order_rejections r WHERE r.order_id = o.id) AS rejected "
            "FROM orders o WHERE o.status = 'pending' ORDER BY o.id LIMIT 50"
        ).fetchall()
        return {
            "enabled": orders.dispatch_enabled(db),
            "orders": [
                {
                    "id": o["id"],
                    "vehicle": o["vehicle"],
                    "pickup": {k: o["stops"][0][k] for k in ("lat", "lng", "address")},
                    "drops": len(o["stops"]) - 1,
                    "offered_driver_id": o["offered_driver_id"],
                    "offer_seconds": o["offer_seconds"],
                    "rejected": o["rejected"],
                }
                for o in waiting
            ],
            "drivers": _drivers(db, driver_ids),
        }


def offer(body: Offer) -> bool:
    """Đặt (hoặc thu lại) lời mời. False nếu đơn không còn chờ."""
    with database.connect() as db:
        if body.driver_id is None:
            return db.execute(
                "UPDATE orders SET offered_driver_id = NULL, offer_expires_at = NULL "
                "WHERE id = %s AND status = 'pending'", (body.order_id,)
            ).rowcount == 1
        placed = db.execute(
            "UPDATE orders SET offered_driver_id = %s, offer_expires_at = now() + make_interval(secs => %s) "
            "WHERE id = %s AND status = 'pending'", (body.driver_id, body.seconds, body.order_id)
        ).rowcount == 1
        if placed:
            last = db.execute(
                "SELECT message FROM order_events WHERE order_id = %s ORDER BY id DESC LIMIT 1", (body.order_id,)
            ).fetchone()
            if not last or last["message"] != _OFFER_MESSAGE:
                orders._log(db, body.order_id, _OFFER_MESSAGE)
    return placed


async def bot(body: BotAction) -> None:
    """Tài xế giả lập phản hồi lời mời: nhận đơn rồi chạy luôn, hoặc từ chối."""
    driver = {"id": body.driver_id, "vehicle": body.vehicle}
    if body.action == "reject":
        orders.reject(driver, body.order_id, "Đang bận (tài xế giả lập)")
        return
    await orders.accept(driver, body.order_id)
    await trips.start(driver)
    orders.begin_trip(body.driver_id)


def set_driver(driver_id: int, changes: DriverSettings) -> dict:
    if changes.location:
        orders.set_location(driver_id, changes.location)  # 409 nếu đang chạy chuyến
    given = changes.model_dump(exclude_unset=True, exclude={"location", "online"})
    # base_rating được phép đặt về null (xoá điểm có sẵn)
    columns = [name for name in ("behavior", *_STATS) if name in given
               and (given[name] is not None or name == "base_rating")]
    with database.connect() as db:
        db.execute("INSERT INTO drivers (driver_id) VALUES (%s) ON CONFLICT DO NOTHING", (driver_id,))
        if columns:
            db.execute(
                f"UPDATE drivers SET {', '.join(f'{name} = %s' for name in columns)} WHERE driver_id = %s",
                (*(given[name] for name in columns), driver_id),
            )
    if changes.online is not None:
        orders.set_online(driver_id, changes.online)
    with database.connect() as db:
        return _drivers(db, [driver_id])[driver_id]


def set_enabled(enabled: bool) -> None:
    with database.connect() as db:
        db.execute("UPDATE dispatch_switch SET enabled = %s WHERE id = 1", (enabled,))
        db.execute("UPDATE orders SET offered_driver_id = NULL, offer_expires_at = NULL WHERE status = 'pending'")


async def driver_card(user_id: int, order_id: int) -> DriverCard:
    """Hồ sơ tài xế của một đơn, chỉ chủ đơn xem được. Không đưa tỉ lệ huỷ cho khách."""
    orders.get(user_id, order_id)  # 404 nếu không phải đơn của mình
    with database.connect() as db:
        driver_id = db.execute("SELECT driver_id FROM orders WHERE id = %s", (order_id,)).fetchone()["driver_id"]
    if not driver_id:
        raise ProblemError(404, "No driver", "Đơn này chưa có tài xế.")
    profile = await clients.call("GET", f"{clients.AUTH_URL}/internal/users/{driver_id}")
    with database.connect() as db:
        info = _drivers(db, [driver_id])[driver_id]
        reviews = db.execute(
            "SELECT id AS order_id, rating AS stars, rating_comment AS comment FROM orders "
            "WHERE driver_id = %s AND rating IS NOT NULL AND rating_comment <> '' ORDER BY id DESC LIMIT 5",
            (driver_id,),
        ).fetchall()
    finished = info["completed"] + info["failed"]
    return DriverCard(
        full_name=profile["full_name"],
        phone=profile["phone"],
        plate=profile["plate"],
        vehicle_model=profile["vehicle_model"],
        vehicle_color=profile["vehicle_color"],
        vehicle=profile["vehicle"],
        vehicle_name=TARIFFS[profile["vehicle"]].name,
        joined=profile["created_at"],
        rating=info["rating"],
        rating_count=info["rating_count"],
        completed=info["completed"],
        success_rate=info["completed"] / finished if finished else None,
        reviews=[Review(**r) for r in reviews],
    )
