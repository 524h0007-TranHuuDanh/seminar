"""tracking-service: đồng hồ giả lập và vị trí tài xế."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from app import simulator
from common import database
from common.errors import ProblemError
from common.identity import current_admin, current_driver, current_user
from common.web import create_app


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init(simulator.SCHEMA)
    task = asyncio.create_task(simulator.run())
    yield
    task.cancel()
    await simulator.http.aclose()


app = create_app("tracking-service", lifespan=lifespan)


class ClockChange(BaseModel):
    # 0 là tạm dừng, 1 là giờ thật
    speed: float | None = Field(default=None, ge=0, le=600)
    skip_minutes: int = Field(default=0, ge=0, le=240)
    auto: bool | None = None


def _clock() -> dict:
    state = simulator.clock()
    return {
        "sim_time": datetime.fromtimestamp(state["now"], timezone.utc).isoformat(timespec="seconds"),
        "speed": state["speed"],
        "auto": state["auto"],
    }


@app.get("/api/tracking/clock", dependencies=[Depends(current_user)])
def read_clock():
    return _clock()


@app.post("/api/tracking/clock", dependencies=[Depends(current_admin)])
def change_clock(change: ClockChange):
    simulator.set_clock(change.speed, change.skip_minutes, change.auto)
    return _clock()


@app.get("/api/tracking/orders/{order_id}")
async def track(order_id: int, user: dict = Depends(current_user)):
    """Vị trí tài xế của một đơn đang chạy. `driver` là null khi chưa có gì để xem."""
    try:
        response = await simulator.http.get(f"{simulator.ORDER_URL}/internal/orders/{order_id}")
    except httpx.HTTPError as exc:
        raise ProblemError(503, "Service unavailable", "order-service đang không phản hồi.") from exc
    order = response.json() if response.is_success else None
    allowed = order and (
        user["role"] == "admin"
        or (user["role"] == "customer" and order["user_id"] == user["id"])
        or (user["role"] == "driver" and order["driver_id"] == user["id"])
    )
    if not allowed:
        raise ProblemError(404, "Order not found", "Không tìm thấy đơn hàng này.")
    leg = simulator.legs().get(order["driver_id"]) if order["status"] in ("accepted", "delivering") else None
    if not leg:
        return {"status": order["status"], "driver": None}
    here = simulator.position(leg, simulator.clock()["now"])
    # Gom đơn: tài xế có thể đang đến chỗ của khách khác. Khi đó chỉ cho xem vị trí xe.
    mine = leg["order_id"] == order_id
    driver = {"lat": here["lat"], "lng": here["lng"], "heading_here": mine}
    if mine:
        driver.update(stop=leg["stop"], path=here["path"], eta_seconds=here["eta_seconds"], arrived=here["arrived"])
    return {"status": order["status"], "driver": driver}


@app.get("/api/tracking/me")
def mine(driver: dict = Depends(current_driver)):
    leg = simulator.legs().get(driver["id"])
    if not leg:
        return {"driver": None}
    return {
        "driver": {
            **simulator.position(leg, simulator.clock()["now"]),
            "order_id": leg["order_id"],
            "stop": leg["stop"],
        }
    }


@app.get("/api/tracking/drivers", dependencies=[Depends(current_admin)])
def drivers():
    now = simulator.clock()["now"]
    return [
        {"driver_id": driver_id, "order_id": leg["order_id"], "stop": leg["stop"], **simulator.position(leg, now)}
        for driver_id, leg in simulator.legs().items()
    ]
