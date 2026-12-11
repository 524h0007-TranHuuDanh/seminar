"""Nổ đơn: mỗi đơn đang chờ có một hàng đợi vài tài xế, mời lần lượt từng người.

Mỗi giây: người đang được mời đã từ chối hoặc hết giờ thì chuyển người kế; hết hàng đợi thì lập
hàng mới. Lập hàng gồm hai bước để tiết kiệm Distance Matrix: lọc thô theo đường chim bay, rồi chỉ
hỏi quãng đường thật cho những người gần nhất (ma trận N x 1, có cache).
"""

import asyncio
import logging
from math import asin, cos, radians, sin, sqrt

from psycopg.types.json import Jsonb

from app import clients, scoring
from app.schemas import Settings
from common import database
from common.errors import ProblemError
from common.schemas import MAX_DROPS

log = logging.getLogger("dispatch")

# Số người nhiều nhất đem đi hỏi quãng đường thật cho một đơn
SHORTLIST = 10
# Chưa có ai phù hợp thì chờ ngần này giây mới tìm lại
RETRY_SECONDS = 5


def settings() -> Settings:
    with database.connect() as db:
        return Settings(**db.execute("SELECT data FROM settings WHERE id = 1").fetchone()["data"])


def save_settings(value: Settings) -> None:
    with database.connect() as db:
        db.execute("UPDATE settings SET data = %s WHERE id = 1", (Jsonb(value.model_dump()),))


def straight_km(a: dict, b: dict) -> float:
    lat1, lng1, lat2, lng2 = map(radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def free(state: dict, drops: int, config: Settings) -> bool:
    return (
        state["online"]
        and state["location"] is not None
        and state["active_orders"] < config.max_active
        and state["active_drops"] + drops <= MAX_DROPS
    )


async def _build(order: dict, drivers: dict, busy: set, skipped: set, config: Settings) -> tuple[list, dict]:
    able = [
        d for d in drivers.values()
        if d["vehicle"] == order["vehicle"] and d["id"] not in order["rejected"]
        and d["id"] not in busy and free(d, order["drops"], config)
    ]
    # Người vừa để lời mời trôi qua nhường lượt, trừ khi không còn ai khác
    able = [d for d in able if d["id"] not in skipped] or able
    able.sort(key=lambda d: straight_km(d["location"], order["pickup"]))
    target = (round(order["pickup"]["lat"], 5), round(order["pickup"]["lng"], 5))
    # Gần không có ai thì tìm xa dần, để đơn ở khu vắng vẫn có người nhận
    for radius in scoring.radii(config.radius_km, config.max_radius_km):
        # Đường thật không ngắn hơn đường chim bay, nên xa hơn bán kính thì khỏi hỏi
        near = [d for d in able if straight_km(d["location"], order["pickup"]) <= radius][:SHORTLIST]
        if not near:
            continue
        origins = [(round(d["location"]["lat"], 5), round(d["location"]["lng"], 5)) for d in near]
        legs, stats = await clients.road_distances(origins, target, order["vehicle"])
        candidates = [
            {
                **{key: d[key] for key in ("completed", "failed", "cancelled", "rating", "idle_seconds")},
                "driver_id": d["id"],
                "name": d["full_name"],
                "address": d["location"]["address"],
                "km": round(leg[0] / 1000, 2),
                "minutes": round(leg[1] / 60),
                "status": "waiting",
            }
            for d, leg in zip(near, legs) if leg
        ]
        queue = scoring.build_queue(candidates, {**config.model_dump(), "radius_km": radius})
        if queue:
            return queue, {**stats, "candidates": len(near), "radius_km": radius}
    return [], {}


def _save(order_id: int, status: str, entries: list) -> None:
    with database.connect() as db:
        db.execute(
            "UPDATE queues SET status = %s, entries = %s, updated_at = now() WHERE order_id = %s",
            (status, Jsonb(entries), order_id),
        )


async def _place(order_id: int, driver_id: int, seconds: int) -> bool:
    body = {"order_id": order_id, "driver_id": driver_id, "seconds": seconds}
    return (await clients.call("POST", f"{clients.ORDER_URL}/internal/offers", json=body))["placed"]


async def _answer_for_bot(order: dict, driver: dict, config: Settings) -> None:
    """Tài xế giả lập phản hồi sau `bot_seconds` giây; loại 'ignore' để lời mời tự hết hạn."""
    waited = config.offer_seconds - order["offer_seconds"]
    if driver["behavior"] not in ("accept", "reject") or waited < min(config.bot_seconds, config.offer_seconds - 2):
        return
    body = {
        "order_id": order["id"], "driver_id": driver["id"], "vehicle": driver["vehicle"],
        "action": driver["behavior"],
    }
    try:
        await clients.call("POST", f"{clients.ORDER_URL}/internal/bot", json=body)
    except ProblemError as exc:
        log.warning("Tài xế giả lập %s không phản hồi được đơn %s: %s", driver["id"], order["id"], exc.detail)


async def _handle(order: dict, row: dict | None, drivers: dict, busy: set, config: Settings) -> None:
    entries = row["entries"] if row else []
    changed = False
    current = next((e for e in entries if e["status"] == "offered"), None)
    if current:
        holding = order["offered_driver_id"] == current["driver_id"] and (order["offer_seconds"] or 0) > 0
        if current["driver_id"] in order["rejected"]:
            current["status"] = "rejected"
        elif holding:
            driver = drivers.get(current["driver_id"])
            if driver:
                await _answer_for_bot(order, driver, config)
            return
        else:
            current["status"] = "expired"
        changed = True

    # Đã có người nhận mà đơn quay lại chờ (họ bỏ đơn): lập hàng đợi mới
    stale = any(e["status"] == "accepted" for e in entries)
    if not stale:
        for entry in entries:
            if entry["status"] != "waiting":
                continue
            driver = drivers.get(entry["driver_id"])
            ready = (
                driver and entry["driver_id"] not in order["rejected"] and entry["driver_id"] not in busy
                and driver["vehicle"] == order["vehicle"] and free(driver, order["drops"], config)
            )
            if ready and await _place(order["id"], entry["driver_id"], config.offer_seconds):
                entry["status"] = "offered"
                busy.add(entry["driver_id"])
                _save(order["id"], "searching", entries)
                return
            entry["status"] = "skipped"
            changed = True

    # Hết hàng đợi. Lần trước không tìm được ai thì chờ một lúc mới tìm lại
    if row and not changed and not stale and row["age"] < RETRY_SECONDS:
        return
    skipped = {e["driver_id"] for e in entries if e["status"] == "expired"}
    queue, stats = await _build(order, drivers, busy, skipped, config)
    if queue and await _place(order["id"], queue[0]["driver_id"], config.offer_seconds):
        queue[0]["status"] = "offered"
        busy.add(queue[0]["driver_id"])
    with database.connect() as db:
        db.execute(
            "INSERT INTO queues (order_id, status, vehicle, address, entries, matrix, pickup) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (order_id) DO UPDATE SET status = EXCLUDED.status, entries = EXCLUDED.entries, "
            "matrix = EXCLUDED.matrix, built_at = now(), updated_at = now()",
            (
                order["id"], "searching" if queue else "nobody", order["vehicle"], order["pickup"]["address"],
                Jsonb(queue), Jsonb(stats), Jsonb(order["pickup"]),
            ),
        )


async def _close(row: dict) -> None:
    """Đơn không còn chờ: ghi lại ai đã nhận, hay đơn bị huỷ."""
    response = await clients.http.get(f"{clients.ORDER_URL}/internal/orders/{row['order_id']}")
    taker = response.json().get("driver_id") if response.is_success else None
    for entry in row["entries"]:
        if entry["status"] == "offered":
            entry["status"] = "accepted" if entry["driver_id"] == taker else "cancelled"
    _save(row["order_id"], "accepted" if taker else "closed", row["entries"])


async def step() -> None:
    profiles = await clients.drivers()
    state = await clients.order_state([p["id"] for p in profiles])
    if not state["enabled"]:
        with database.connect() as db:
            db.execute("DELETE FROM queues WHERE status IN ('searching', 'nobody')")
        return
    config = settings()
    drivers = {p["id"]: {**p, **state["drivers"][str(p["id"])]} for p in profiles}
    with database.connect() as db:
        rows = {
            r["order_id"]: r for r in db.execute(
                "SELECT *, EXTRACT(EPOCH FROM now() - built_at)::float AS age FROM queues"
            )
        }
    waiting = {o["id"] for o in state["orders"]}
    for row in rows.values():
        if row["status"] in ("searching", "nobody") and row["order_id"] not in waiting:
            await _close(row)
    # Mỗi tài xế chỉ giữ một lời mời một lúc
    busy = {o["offered_driver_id"] for o in state["orders"] if (o["offer_seconds"] or 0) > 0}
    for order in state["orders"]:
        try:
            await _handle(order, rows.get(order["id"]), drivers, busy, config)
        except ProblemError as exc:
            log.warning("Chưa điều phối được đơn %s: %s", order["id"], exc.detail)


async def run() -> None:
    while True:
        try:
            await step()
        except Exception:  # vòng lặp nền không được chết vì một lần lỗi
            log.exception("Lỗi nhịp điều phối")
        await asyncio.sleep(1)
