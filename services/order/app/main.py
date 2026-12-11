"""order-service: báo giá, đơn hàng, tài xế, gom đơn."""

from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI

from app import clients, dispatching, orders, quotes, trips
from app.db import SCHEMA
from app.pricing import TARIFFS
from app.schemas import (
    AdminSummary,
    Arrival,
    BotAction,
    CancelRequest,
    DispatchSwitch,
    DriverBoard,
    DriverCard,
    DriverIds,
    DriverSettings,
    Location,
    Offer,
    Online,
    Order,
    OrderRequest,
    PickupDistances,
    QuoteRequest,
    QuoteResponse,
    Rating,
    Reason,
    StopDone,
    StopFailed,
    TripPlan,
)
from common import database
from common.identity import current_admin, current_customer, current_driver, current_user
from common.web import create_app


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init(SCHEMA)
    yield
    await clients.http.aclose()


app = create_app("order-service", lifespan=lifespan)


@app.get("/api/vehicles", dependencies=[Depends(current_user)])
async def vehicles():
    return [{"vehicle": key, "name": t.name, "capacity": t.capacity} for key, t in TARIFFS.items()]


@app.post("/api/quote", response_model=QuoteResponse, dependencies=[Depends(current_user)])
async def quote(request: QuoteRequest):
    """Điểm lấy + các điểm giao -> thứ tự giao tối ưu và giá từng loại xe."""
    return await quotes.quote(request)


# --------------------------------------------------------------------------- khách


@app.post("/api/orders", response_model=Order, status_code=201)
async def create(body: OrderRequest, user: dict = Depends(current_customer)):
    return await orders.create(user["id"], body)


@app.get("/api/orders", response_model=list[Order])
def list_orders(user: dict = Depends(current_customer)):
    return orders.list_for(user["id"])


@app.post("/api/orders/{order_id}/cancel", response_model=Order)
async def cancel(order_id: int, body: CancelRequest | None = None, user: dict = Depends(current_customer)):
    driver_id = await orders.cancel(user["id"], order_id, body.reason if body else "")
    if driver_id:
        await trips.replan(driver_id)
    return orders.get(user["id"], order_id)


@app.post("/api/orders/{order_id}/rating", response_model=Order)
def rate(order_id: int, body: Rating, user: dict = Depends(current_customer)):
    return orders.rate(user["id"], order_id, body.stars, body.comment)


@app.get("/api/orders/{order_id}/driver", response_model=DriverCard)
async def driver_card(order_id: int, user: dict = Depends(current_customer)):
    return await dispatching.driver_card(user["id"], order_id)


# --------------------------------------------------------------------------- tài xế


@app.get("/api/driver/orders", response_model=DriverBoard)
def board(driver: dict = Depends(current_driver)):
    return orders.board(driver)


@app.post("/api/driver/online", status_code=204)
def set_online(body: Online, driver: dict = Depends(current_driver)):
    orders.set_online(driver["id"], body.online)


@app.get("/api/driver/trip", response_model=TripPlan)
async def trip(mode: Literal["distance", "time"] = "distance", driver: dict = Depends(current_driver)):
    """Một tuyến chung cho mọi đơn đang nhận."""
    return await trips.plan(driver, mode)


@app.post("/api/driver/location", status_code=204)
def set_location(body: Location, driver: dict = Depends(current_driver)):
    orders.set_location(driver["id"], body)


@app.get("/api/driver/distances", response_model=PickupDistances)
async def distances(driver: dict = Depends(current_driver)):
    return await trips.pickup_distances(driver)


@app.post("/api/driver/trip/start", status_code=204)
def begin(driver: dict = Depends(current_driver)):
    orders.begin_trip(driver["id"])


@app.post("/api/driver/orders/{order_id}/accept", response_model=Order)
async def accept(order_id: int, driver: dict = Depends(current_driver)):
    order = await orders.accept(driver, order_id)
    await trips.start(driver)
    return order


@app.post("/api/driver/orders/{order_id}/reject", status_code=204)
def reject(order_id: int, body: Reason, driver: dict = Depends(current_driver)):
    orders.reject(driver, order_id, body.reason)


@app.post("/api/driver/orders/{order_id}/release", status_code=204)
async def release(order_id: int, body: Reason, driver: dict = Depends(current_driver)):
    orders.release(driver, order_id, body.reason)
    await trips.replan(driver["id"])


@app.post("/api/driver/orders/{order_id}/advance", response_model=Order)
async def advance(order_id: int, done: StopDone, driver: dict = Depends(current_driver)):
    order = await orders.finish_stop(driver["id"], order_id, done.stop)
    await trips.replan(driver["id"])
    return order


@app.post("/api/driver/orders/{order_id}/fail", response_model=Order)
async def fail(order_id: int, body: StopFailed, driver: dict = Depends(current_driver)):
    order = await orders.finish_stop(driver["id"], order_id, body.stop, failure=body.reason)
    await trips.replan(driver["id"])
    return order


# --------------------------------------------------------------------------- admin


@app.get("/api/admin/orders", response_model=AdminSummary, dependencies=[Depends(current_admin)])
def admin_orders():
    return orders.summary()


# --------------------------------------------------------------------------- nội bộ (gateway không mở)


@app.get("/internal/journeys")
def journeys():
    return trips.journeys()


@app.post("/internal/arrivals")
async def arrived(body: Arrival):
    """tracking-service báo xe giả lập đã tới nơi: xác nhận lấy/giao thay tài xế."""
    await orders.finish_stop(body.driver_id, body.order_id, body.stop)
    await trips.replan(body.driver_id)
    return {}


@app.get("/internal/orders/{order_id}")
def tracked(order_id: int):
    return orders.tracked(order_id)


@app.post("/internal/dispatch")
def dispatch_state(body: DriverIds):
    return dispatching.state(body.driver_ids)


@app.post("/internal/offers")
def offer(body: Offer):
    return {"placed": dispatching.offer(body)}


@app.post("/internal/bot")
async def bot(body: BotAction):
    await dispatching.bot(body)
    return {}


@app.put("/internal/drivers/{driver_id}")
def set_driver(driver_id: int, body: DriverSettings):
    return dispatching.set_driver(driver_id, body)


@app.put("/internal/settings")
def set_dispatch(body: DispatchSwitch):
    dispatching.set_enabled(body.enabled)
    return {}
