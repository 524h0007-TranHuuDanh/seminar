"""dispatch-service: chọn tài xế cho đơn (nổ đơn) và quản lý đội tài xế."""

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query

from app import clients, engine, fleet
from app.db import SCHEMA
from app.schemas import DriverForm, NewDriver, Seed, Settings, SettingsView
from common import database
from common.errors import ProblemError
from common.identity import current_admin, current_user
from common.schemas import Vehicle
from common.web import create_app

SEEDING = os.environ.get("SEED_DEMO_USER", "true").lower() == "true"


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init(SCHEMA)
    task = asyncio.create_task(engine.run())
    yield
    task.cancel()
    await clients.http.aclose()


app = create_app("dispatch-service", lifespan=lifespan)
admin = [Depends(current_admin)]


@app.get("/api/dispatch/nearby", dependencies=[Depends(current_user)])
async def nearby(vehicle: Vehicle, lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180)):
    return await fleet.nearby(lat, lng, vehicle)


async def _view() -> SettingsView:
    state = await clients.order_state([])
    return SettingsView(**engine.settings().model_dump(), enabled=state["enabled"])


@app.get("/api/admin/dispatch/settings", response_model=SettingsView, dependencies=admin)
async def read_settings():
    return await _view()


@app.put("/api/admin/dispatch/settings", response_model=SettingsView, dependencies=admin)
async def change_settings(body: SettingsView):
    engine.save_settings(Settings(**body.model_dump(exclude={"enabled"})))
    if body.enabled != (await clients.order_state([]))["enabled"]:
        await clients.call("PUT", f"{clients.ORDER_URL}/internal/settings", json={"enabled": body.enabled})
    return await _view()


@app.get("/api/admin/dispatch/queues", dependencies=admin)
def queues():
    with database.connect() as db:
        rows = db.execute("SELECT * FROM queues ORDER BY order_id DESC LIMIT 15").fetchall()
    return [{k: v for k, v in row.items() if k not in ("built_at", "updated_at")} for row in rows]


@app.get("/api/admin/drivers", dependencies=admin)
async def list_drivers():
    return await fleet.listing()


@app.post("/api/admin/drivers", status_code=201, dependencies=admin)
async def create_driver(body: NewDriver):
    return await fleet.create(body)


@app.post("/api/admin/drivers/seed", dependencies=admin)
async def seed_drivers(body: Seed):
    if not SEEDING:
        raise ProblemError(403, "Forbidden", "Tạo tài xế mẫu đang tắt (SEED_DEMO_USER=false).")
    return await fleet.seed(body)


@app.put("/api/admin/drivers/{driver_id}", status_code=204, dependencies=admin)
async def update_driver(driver_id: int, body: DriverForm):
    await fleet.update(driver_id, body)
