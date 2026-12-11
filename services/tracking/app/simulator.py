"""Cho xe chạy theo đồng hồ giả lập.

Mỗi nhịp hỏi order-service xem tài xế nào đang đi tới đâu. Đích đổi thì mở một chặng mới (đường đi
lấy từ map-service, thời gian từ distance-matrix-service). Xe tới nơi mà đang bật tự động thì báo
order-service xác nhận lấy/giao; tắt tự động thì xe đứng chờ tài xế bấm.
"""

import asyncio
import json
import logging
import os
import time

import httpx
from psycopg.types.json import Jsonb

from app.motion import meters, progress, sim_now, split
from common import database

ORDER_URL = os.environ.get("ORDER_URL", "http://order:8000")
MAP_URL = os.environ.get("MAP_URL", "http://map:8000")
MATRIX_URL = os.environ.get("DISTANCE_MATRIX_URL", "http://distance-matrix:8000")

# Thời gian dừng giao nhận ở mỗi điểm (giờ giả lập)
DWELL_SECONDS = 60
# Tốc độ ước lượng khi không hỏi được Distance Matrix: 20 km/h
FALLBACK_MPS = 20 / 3.6

http = httpx.AsyncClient(timeout=httpx.Timeout(20.0))
log = logging.getLogger("tracking")

SCHEMA = """
CREATE TABLE IF NOT EXISTS clock (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    sim_base  DOUBLE PRECISION NOT NULL,
    real_base DOUBLE PRECISION NOT NULL,
    speed     DOUBLE PRECISION NOT NULL,
    auto      BOOLEAN NOT NULL
);
INSERT INTO clock VALUES (1, extract(epoch FROM now()), extract(epoch FROM now()), 10, FALSE)
    ON CONFLICT (id) DO NOTHING;

-- Chặng đang chạy của mỗi tài xế
CREATE TABLE IF NOT EXISTS legs (
    driver_id INTEGER PRIMARY KEY,
    order_id  INTEGER NOT NULL,
    stop      INTEGER NOT NULL,
    start_key TEXT NOT NULL,
    path      JSONB NOT NULL,
    duration  DOUBLE PRECISION NOT NULL,
    started   DOUBLE PRECISION NOT NULL,
    confirmed BOOLEAN NOT NULL DEFAULT FALSE
);
"""


def clock() -> dict:
    with database.connect() as db:
        row = db.execute("SELECT * FROM clock WHERE id = 1").fetchone()
    row["now"] = sim_now(row["sim_base"], row["real_base"], row["speed"], time.time())
    return row


def set_clock(speed: float | None, skip_minutes: int, auto: bool | None) -> None:
    with database.connect() as db:
        row = db.execute("SELECT * FROM clock WHERE id = 1 FOR UPDATE").fetchone()
        real = time.time()
        now = sim_now(row["sim_base"], row["real_base"], row["speed"], real)
        if auto and not row["auto"]:
            # Xe đã đứng chờ từ lâu: coi như vừa tới, để chặng sau không nhảy vọt
            db.execute("UPDATE legs SET started = %s - duration WHERE started + duration < %s", (now, now))
        db.execute(
            "UPDATE clock SET sim_base = %s, real_base = %s, speed = %s, auto = %s WHERE id = 1",
            (
                now + skip_minutes * 60,
                real,
                row["speed"] if speed is None else speed,
                row["auto"] if auto is None else auto,
            ),
        )


def legs() -> dict[int, dict]:
    with database.connect() as db:
        return {row["driver_id"]: row for row in db.execute("SELECT * FROM legs").fetchall()}


def position(leg: dict, now: float) -> dict:
    done = progress(leg["started"], leg["duration"], now)
    here, remaining = split(leg["path"], done)
    return {
        "lat": here[0],
        "lng": here[1],
        "path": remaining,
        "eta_seconds": round(max(0.0, leg["started"] + leg["duration"] - now)),
        "arrived": done >= 1,
    }


async def _path_and_duration(origin: tuple, target: tuple, vehicle: str) -> tuple[list, float]:
    path = [list(origin), list(target)]
    duration = meters(origin, target) / FALLBACK_MPS
    if meters(origin, target) < 20:
        return path, 0.0
    try:
        points = [{"lat": p[0], "lng": p[1]} for p in (origin, target)]
        response = await http.post(f"{MAP_URL}/api/route", json={"stops": points, "vehicle": vehicle})
        response.raise_for_status()
        path = response.json()["path"] or path
        response = await http.post(
            f"{MATRIX_URL}/legs", json={"vehicle": vehicle, "pairs": [[list(origin), list(target)]]}
        )
        response.raise_for_status()
        leg = response.json()["legs"][0]
        if leg:
            duration = leg[1]
    except (httpx.HTTPError, KeyError, ValueError):
        log.warning("Không lấy được đường đi, cho xe đi thẳng")
    return path, duration


async def _start_leg(job: dict, previous: dict | None, now: float) -> None:
    target = (job["target"]["lat"], job["target"]["lng"])
    start = (job["start"]["lat"], job["start"]["lng"]) if job["start"] else None
    start_key = json.dumps(start)
    if start and (previous is None or previous["start_key"] != start_key):
        origin = start  # vừa lấy/giao xong ở đó
    elif previous:
        here, _ = split(previous["path"], progress(previous["started"], previous["duration"], now))
        origin = (here[0], here[1])  # đổi đích giữa đường
    else:
        origin = (target[0] - 0.003, target[1] - 0.003)  # chuyến mới: xe xuất phát cách điểm lấy ~500 m

    started = now
    if previous and previous["confirmed"]:
        # Tính từ lúc tới điểm trước, nhờ vậy tua đồng hồ chạy qua được nhiều chặng
        started = previous["started"] + previous["duration"] + DWELL_SECONDS
    path, duration = await _path_and_duration(origin, target, job["vehicle"])
    with database.connect() as db:
        db.execute(
            "INSERT INTO legs (driver_id, order_id, stop, start_key, path, duration, started, confirmed) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, FALSE) ON CONFLICT (driver_id) DO UPDATE SET "
            "order_id = EXCLUDED.order_id, stop = EXCLUDED.stop, start_key = EXCLUDED.start_key, "
            "path = EXCLUDED.path, duration = EXCLUDED.duration, started = EXCLUDED.started, confirmed = FALSE",
            (
                job["driver_id"], job["target"]["order_id"], job["target"]["stop"], start_key,
                Jsonb(path), duration, started,
            ),
        )


async def step() -> bool:
    """Một nhịp. Trả True nếu vừa có xe tới nơi (nên chạy tiếp ngay để đuổi kịp đồng hồ)."""
    response = await http.get(f"{ORDER_URL}/internal/journeys")
    response.raise_for_status()
    jobs = response.json()
    state = clock()
    current = legs()
    arrived = False
    for job in jobs:
        leg = current.get(job["driver_id"])
        target = job["target"]
        if leg is None or (leg["order_id"], leg["stop"]) != (target["order_id"], target["stop"]):
            await _start_leg(job, leg, state["now"])
            arrived = arrived or bool(leg and leg["confirmed"])
        elif (state["auto"] or job["auto"]) and progress(leg["started"], leg["duration"], state["now"]) >= 1:
            body = {"driver_id": job["driver_id"], "order_id": leg["order_id"], "stop": leg["stop"]}
            result = await http.post(f"{ORDER_URL}/internal/arrivals", json=body)
            if result.is_success:
                with database.connect() as db:
                    db.execute("UPDATE legs SET confirmed = TRUE WHERE driver_id = %s", (job["driver_id"],))
                arrived = True
    idle = [driver for driver in current if driver not in {job["driver_id"] for job in jobs}]
    if idle:
        with database.connect() as db:
            db.execute("DELETE FROM legs WHERE driver_id = ANY(%s)", (idle,))
    return arrived


async def run() -> None:
    while True:
        try:
            for _ in range(40):
                if not await step():
                    break
        except Exception:  # vòng lặp nền không được chết vì một lần lỗi
            log.exception("Lỗi nhịp giả lập")
        await asyncio.sleep(1)
