"""Đơn hàng: khách đặt/huỷ/đánh giá, tài xế nhận/từ chối/đi/hoàn thành.

Mọi thay đổi trạng thái đặt điều kiện trạng thái cũ trong WHERE: hai người bấm cùng lúc thì
PostgreSQL khoá dòng và chỉ một người thành công. Mỗi thay đổi ghi một dòng vào order_events
trong cùng giao dịch.
"""

from psycopg.types.json import Jsonb

from app import clients, quotes
from app.pricing import TARIFFS
from app.schemas import (
    AdminSummary,
    Driver,
    DriverBoard,
    Event,
    Location,
    Order,
    OrderRequest,
    QuoteRequest,
    Review,
    Stop,
)
from common import database
from common.errors import ProblemError
from common.schemas import MAX_ACTIVE_ORDERS, MAX_DROPS, LatLng

_ACTIVE = "('accepted', 'delivering')"
_ENDED = "('completed', 'failed')"
_FIELDS = (
    "id", "status", "keep_order", "done", "failed", "vehicle", "distance_km", "duration_min", "fee_vnd",
    "discount_vnd", "voucher_code", "rating", "rating_comment",
)


def _ratings(db, driver_ids: list[int]) -> dict[int, tuple[float, int]]:
    """Điểm trung bình: đánh giá thật cộng với số liệu có sẵn của tài xế."""
    rows = db.execute(
        "SELECT driver_id, ROUND((SUM(total) / SUM(count))::numeric, 1)::float AS average, "
        "SUM(count)::int AS count FROM ("
        "  SELECT driver_id, SUM(rating)::float AS total, COUNT(rating) AS count FROM orders "
        "  WHERE driver_id = ANY(%s) AND rating IS NOT NULL GROUP BY driver_id "
        "  UNION ALL SELECT driver_id, base_rating * base_rating_count, base_rating_count FROM drivers "
        "  WHERE driver_id = ANY(%s) AND base_rating IS NOT NULL AND base_rating_count > 0"
        ") AS parts GROUP BY driver_id",
        (driver_ids, driver_ids),
    ).fetchall()
    return {r["driver_id"]: (r["average"], r["count"]) for r in rows}


def _order(row: dict, events: list[Event], ratings: dict) -> Order:
    driver = None
    if row["driver_name"]:
        average, count = ratings.get(row["driver_id"], (None, 0))
        driver = Driver(
            full_name=row["driver_name"], phone=row["driver_phone"], rating=average, rating_count=count,
            plate=row["driver_plate"], vehicle_model=row["driver_model"],
        )
    return Order(
        **{key: row[key] for key in _FIELDS},
        delivered=len(row["done"]),
        vehicle_name=TARIFFS[row["vehicle"]].name,
        driver=driver,
        events=events,
        stops=[Stop(**stop) for stop in row["stops"]],
        created_at=row["created_at"].isoformat(timespec="seconds"),
    )


def _query(condition: str, params: tuple) -> list[Order]:
    with database.connect() as db:
        rows = db.execute("SELECT * FROM orders " + condition, params).fetchall()
        events: dict[int, list[Event]] = {}
        for e in db.execute(
            "SELECT * FROM order_events WHERE order_id = ANY(%s) ORDER BY id", ([r["id"] for r in rows],)
        ):
            events.setdefault(e["order_id"], []).append(
                Event(id=e["id"], message=e["message"], at=e["created_at"].isoformat(timespec="seconds"))
            )
        ratings = _ratings(db, [r["driver_id"] for r in rows if r["driver_id"]])
    return [_order(row, events.get(row["id"], []), ratings) for row in rows]


def _log(db, order_id: int, message: str) -> None:
    db.execute("INSERT INTO order_events (order_id, message) VALUES (%s, %s)", (order_id, message))


def _change(order_id: int, message: str, sql: str, params: tuple) -> bool:
    """Chạy một UPDATE có điều kiện; đổi được đúng một dòng thì ghi lịch sử."""
    with database.connect() as db:
        changed = db.execute(sql, params).rowcount == 1
        if changed:
            _log(db, order_id, message)
    return changed


async def _return_voucher(order_id: int) -> None:
    """Đơn huỷ hoặc không giao được: trả lượt voucher cho khách."""
    with database.connect() as db:
        row = db.execute("SELECT redemption_id FROM orders WHERE id = %s", (order_id,)).fetchone()
    if row and row["redemption_id"]:
        await clients.release_voucher(row["redemption_id"])


async def create(user_id: int, request: OrderRequest) -> Order:
    # Không tin giá từ client: tính lại ở server (thường trúng cache của lần báo giá vừa rồi)
    quote = await quotes.quote(
        QuoteRequest(
            pickup=LatLng(lat=request.pickup.lat, lng=request.pickup.lng),
            drops=[LatLng(lat=d.lat, lng=d.lng) for d in request.drops],
            optimize=request.optimize,
        )
    )
    choice = next(v for v in quote.vehicles if v.vehicle == request.vehicle)
    if not choice.available:
        raise ProblemError(409, "Vehicle unavailable", choice.reason or "Loại xe này không dùng được.")
    if choice.fee_vnd != request.expected_fee_vnd:
        raise ProblemError(409, "Price changed", "Giá vừa thay đổi, hãy xem lại giá mới rồi đặt.")

    code = request.voucher_code.strip().upper()
    redemption = {"id": None, "discount_vnd": 0}
    if code:
        redemption = await clients.redeem_voucher(code, user_id, choice.fee_vnd, choice.vehicle)

    try:
        if redemption["discount_vnd"] != request.expected_discount_vnd:
            raise ProblemError(409, "Price changed", "Mức giảm của voucher vừa thay đổi, hãy xem lại rồi đặt.")
        stops = [request.pickup, *(request.drops[i] for i in quote.order)]
        with database.connect() as db:
            order_id = db.execute(
                "INSERT INTO orders (user_id, vehicle, distance_km, duration_min, fee_vnd, stops, keep_order, "
                "voucher_code, redemption_id, discount_vnd) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (
                    user_id,
                    choice.vehicle,
                    choice.distance_km,
                    choice.duration_min,
                    choice.fee_vnd,
                    Jsonb([s.model_dump() for s in stops]),
                    not request.optimize,
                    code or None,
                    redemption["id"],
                    redemption["discount_vnd"],
                ),
            ).fetchone()["id"]
            _log(db, order_id, "Đã đặt đơn, đang tìm tài xế.")
    except Exception:
        if redemption["id"]:
            await clients.release_voucher(redemption["id"])
        raise
    return get(user_id, order_id)


def get(user_id: int, order_id: int) -> Order:
    found = _query("WHERE id = %s AND user_id = %s", (order_id, user_id))
    if not found:
        raise ProblemError(404, "Order not found", "Không tìm thấy đơn hàng này.")
    return found[0]


def list_for(user_id: int) -> list[Order]:
    return _query("WHERE user_id = %s ORDER BY id DESC LIMIT 50", (user_id,))


async def cancel(user_id: int, order_id: int, reason: str) -> int | None:
    """Trả về id tài xế đang nhận đơn (nếu có) để tính lại tuyến cho họ."""
    get(user_id, order_id)  # 404 nếu không phải đơn của mình
    message = "Bạn đã huỷ đơn." + (f" Lý do: {reason.strip()}" if reason.strip() else "")
    with database.connect() as db:
        row = db.execute(
            "UPDATE orders SET status = 'cancelled' WHERE id = %s AND user_id = %s "
            "AND status IN ('pending', 'accepted') RETURNING driver_id",
            (order_id, user_id),
        ).fetchone()
        if row:
            _log(db, order_id, message)
    if not row:
        raise ProblemError(409, "Cannot cancel", "Tài xế đã lấy hàng hoặc đơn đã kết thúc, không huỷ được.")
    await _return_voucher(order_id)
    return row["driver_id"]


def rate(user_id: int, order_id: int, stars: int, comment: str) -> Order:
    get(user_id, order_id)
    rated = _change(
        order_id,
        f"Bạn đã đánh giá tài xế {stars} sao.",
        "UPDATE orders SET rating = %s, rating_comment = %s "
        "WHERE id = %s AND user_id = %s AND status = 'completed' AND rating IS NULL",
        (stars, comment.strip(), order_id, user_id),
    )
    if not rated:
        raise ProblemError(409, "Cannot rate", "Chỉ đánh giá được một lần, sau khi đơn hoàn thành.")
    return get(user_id, order_id)


# --------------------------------------------------------------------------- tài xế


def _assigned(driver_id: int, order_id: int) -> Order:
    found = _query("WHERE id = %s AND driver_id = %s", (order_id, driver_id))
    if not found:
        raise ProblemError(404, "Order not found", "Bạn không nhận đơn này.")
    return found[0]


def _preview(order: Order) -> Order:
    """Chưa nhận đơn thì chưa được xem tên, số điện thoại, ghi chú, lịch sử của đơn."""
    hidden = {"contact_name": "", "phone": "", "note": ""}
    return order.model_copy(update={"events": [], "stops": [s.model_copy(update=hidden) for s in order.stops]})


def active_orders(driver_id: int) -> list[Order]:
    return _query(f"WHERE driver_id = %s AND status IN {_ACTIVE} ORDER BY id", (driver_id,))


def location(driver_id: int) -> Location | None:
    with database.connect() as db:
        row = db.execute(
            "SELECT lat, lng, address FROM driver_positions WHERE driver_id = %s", (driver_id,)
        ).fetchone()
    return Location(**row) if row else None


def _save_location(db, driver_id: int, lat: float, lng: float, address: str) -> None:
    db.execute(
        "INSERT INTO driver_positions (driver_id, lat, lng, address) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (driver_id) DO UPDATE SET lat = EXCLUDED.lat, lng = EXCLUDED.lng, address = EXCLUDED.address",
        (driver_id, lat, lng, address),
    )


def started(driver_id: int) -> bool:
    with database.connect() as db:
        row = db.execute("SELECT started FROM driver_plans WHERE driver_id = %s", (driver_id,)).fetchone()
    return bool(row and row["started"])


def set_location(driver_id: int, place: Location) -> None:
    if started(driver_id):
        raise ProblemError(409, "Trip running", "Đang chạy chuyến, vị trí được cập nhật theo xe.")
    with database.connect() as db:
        _save_location(db, driver_id, place.lat, place.lng, place.address)


def begin_trip(driver_id: int) -> None:
    """Tài xế chấp nhận lộ trình: từ lúc này xe mới chạy."""
    orders = active_orders(driver_id)
    if not orders:
        raise ProblemError(409, "No orders", "Bạn chưa nhận đơn nào.")
    with database.connect() as db:
        changed = db.execute(
            "UPDATE driver_plans SET started = TRUE WHERE driver_id = %s AND NOT started", (driver_id,)
        ).rowcount == 1
        if changed:
            for order in orders:
                _log(db, order.id, "Tài xế đã chấp nhận lộ trình và đang trên đường đến.")


def dispatch_enabled(db) -> bool:
    return db.execute("SELECT enabled FROM dispatch_switch WHERE id = 1").fetchone()["enabled"]


def online(db, driver_id: int) -> bool:
    row = db.execute("SELECT online FROM drivers WHERE driver_id = %s", (driver_id,)).fetchone()
    return row["online"] if row else True


def set_online(driver_id: int, value: bool) -> None:
    with database.connect() as db:
        db.execute(
            "INSERT INTO drivers (driver_id, online) VALUES (%s, %s) "
            "ON CONFLICT (driver_id) DO UPDATE SET online = EXCLUDED.online",
            (driver_id, value),
        )
        if not value:
            db.execute(
                "UPDATE orders SET offered_driver_id = NULL, offer_expires_at = NULL "
                "WHERE offered_driver_id = %s AND status = 'pending'",
                (driver_id,),
            )


def available_orders(driver: dict) -> list[Order]:
    with database.connect() as db:
        if not online(db, driver["id"]):
            return []
        offered = (
            "AND offered_driver_id = %s AND offer_expires_at > now() " if dispatch_enabled(db) else ""
        )
    return _query(
        "WHERE status = 'pending' AND vehicle = %s AND NOT EXISTS (SELECT 1 FROM order_rejections r "
        f"WHERE r.order_id = orders.id AND r.driver_id = %s) {offered}ORDER BY id LIMIT 30",
        (driver["vehicle"], driver["id"], *([driver["id"]] if offered else [])),
    )


def board(driver: dict) -> DriverBoard:
    available = available_orders(driver)
    history = _query(f"WHERE driver_id = %s AND status IN {_ENDED} ORDER BY id DESC LIMIT 30", (driver["id"],))
    with database.connect() as db:
        totals = db.execute(
            "SELECT COUNT(*) AS count, COALESCE(SUM(fee_vnd), 0) AS earned FROM orders "
            "WHERE driver_id = %s AND status = 'completed'",
            (driver["id"],),
        ).fetchone()
        average, count = _ratings(db, [driver["id"]]).get(driver["id"], (None, 0))
        reviews = db.execute(
            "SELECT id AS order_id, rating AS stars, rating_comment AS comment FROM orders "
            "WHERE driver_id = %s AND rating IS NOT NULL ORDER BY id DESC LIMIT 20",
            (driver["id"],),
        ).fetchall()
        working = online(db, driver["id"])
        enabled = dispatch_enabled(db)
        offers = db.execute(
            "SELECT id, EXTRACT(EPOCH FROM offer_expires_at - now())::int AS seconds FROM orders "
            "WHERE status = 'pending' AND offered_driver_id = %s AND offer_expires_at > now()",
            (driver["id"],),
        ).fetchall()
    return DriverBoard(
        online=working,
        dispatch=enabled,
        offers={o["id"]: o["seconds"] for o in offers},
        location=location(driver["id"]),
        started=started(driver["id"]),
        active=active_orders(driver["id"]),
        max_orders=MAX_ACTIVE_ORDERS,
        max_drops=MAX_DROPS,
        available=[_preview(o) for o in available],
        history=history,
        completed_count=totals["count"],
        earned_vnd=totals["earned"],
        rating=average,
        rating_count=count,
        reviews=[Review(**r) for r in reviews],
    )


async def accept(driver: dict, order_id: int) -> Order:
    contact = await clients.call("GET", f"{clients.AUTH_URL}/internal/users/{driver['id']}")
    with database.connect() as db:
        # PostgreSQL cho hai giao dịch chạy song song: nếu không khoá, cùng một tài xế bấm nhận
        # nhiều đơn một lúc sẽ đều thấy "chưa đủ 3". Khoá theo tài xế tới khi giao dịch xong.
        db.execute("SELECT pg_advisory_xact_lock(%s)", (driver["id"],))
        current = db.execute(
            "SELECT COUNT(*) AS orders, COALESCE(SUM(jsonb_array_length(stops) - 1), 0) AS drops "
            f"FROM orders WHERE driver_id = %s AND status IN {_ACTIVE}",
            (driver["id"],),
        ).fetchone()
        # Đang điều phối thì chỉ người được mời mới nhận được, và còn trong thời gian chờ
        offered = (
            "AND offered_driver_id = %s AND offer_expires_at > now() " if dispatch_enabled(db) else ""
        )
        accepted = current["orders"] < MAX_ACTIVE_ORDERS and db.execute(
            "UPDATE orders SET status = 'accepted', driver_id = %s, driver_name = %s, driver_phone = %s, "
            "driver_plate = %s, driver_model = %s, offered_driver_id = NULL, offer_expires_at = NULL "
            "WHERE id = %s AND status = 'pending' AND vehicle = %s AND jsonb_array_length(stops) - 1 <= %s "
            "AND NOT EXISTS (SELECT 1 FROM order_rejections r WHERE r.order_id = orders.id AND r.driver_id = %s) "
            f"{offered}",
            (
                driver["id"],
                contact["full_name"],
                contact["phone"],
                contact["plate"],
                " ".join(filter(None, (contact["vehicle_model"], contact["vehicle_color"]))),
                order_id,
                driver["vehicle"],
                MAX_DROPS - current["drops"],
                driver["id"],
                *([driver["id"]] if offered else []),
            ),
        ).rowcount == 1
        if accepted:
            _log(db, order_id, f"Tài xế {contact['full_name']} đã nhận đơn.")
    if not accepted:
        raise ProblemError(
            409,
            "Cannot accept",
            f"Không nhận được: đơn đã có người nhận hoặc đã huỷ, lời mời đã hết hạn, hoặc chuyến của bạn vượt quá "
            f"{MAX_ACTIVE_ORDERS} đơn / {MAX_DROPS} điểm giao.",
        )
    return _assigned(driver["id"], order_id)


def _remember_rejection(db, order_id: int, driver_id: int, reason: str, kind: str) -> None:
    db.execute(
        "INSERT INTO order_rejections (order_id, driver_id, reason, kind) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (order_id, driver_id) DO UPDATE SET reason = EXCLUDED.reason, kind = EXCLUDED.kind",
        (order_id, driver_id, reason, kind),
    )


def reject(driver: dict, order_id: int, reason: str) -> None:
    """Từ chối một đơn đang chờ: đơn vẫn chờ tài xế khác, tài xế này không thấy lại."""
    with database.connect() as db:
        row = db.execute(
            "SELECT 1 FROM orders WHERE id = %s AND status = 'pending' AND vehicle = %s FOR UPDATE",
            (order_id, driver["vehicle"]),
        ).fetchone()
        if row:
            _remember_rejection(db, order_id, driver["id"], reason, "reject")
            db.execute(
                "UPDATE orders SET offered_driver_id = NULL, offer_expires_at = NULL "
                "WHERE id = %s AND offered_driver_id = %s",
                (order_id, driver["id"]),
            )
            _log(db, order_id, f"Một tài xế đã từ chối đơn. Lý do: {reason}")
    if not row:
        raise ProblemError(409, "Cannot reject", "Đơn này không còn chờ tài xế.")


def release(driver: dict, order_id: int, reason: str) -> None:
    """Bỏ đơn đã nhận khi chưa lấy hàng: đơn quay lại hàng chờ cho tài xế khác."""
    with database.connect() as db:
        released = db.execute(
            "UPDATE orders SET status = 'pending', driver_id = NULL, driver_name = NULL, driver_phone = NULL, "
            "driver_plate = '', driver_model = '' "
            "WHERE id = %s AND driver_id = %s AND status = 'accepted'",
            (order_id, driver["id"]),
        ).rowcount == 1
        if released:
            _remember_rejection(db, order_id, driver["id"], reason, "release")
            _log(db, order_id, f"Tài xế đã huỷ nhận đơn, đang tìm tài xế khác. Lý do: {reason}")
    if not released:
        raise ProblemError(409, "Cannot release", "Chỉ bỏ được đơn khi chưa lấy hàng.")


async def finish_stop(driver_id: int, order_id: int, stop: int, failure: str | None = None) -> Order:
    """stop 0: đã lấy hàng. stop i: đã giao điểm i, hoặc không giao được nếu có `failure`."""
    order = _assigned(driver_id, order_id)
    if order.status in ("accepted", "delivering") and not started(driver_id):
        raise ProblemError(409, "Route not confirmed", "Hãy bấm chấp nhận lộ trình trước.")
    drops = len(order.stops) - 1
    done = order.done
    failed = [f.model_dump() for f in order.failed]
    closed = {*done, *(f["stop"] for f in failed)}
    if stop == 0:
        allowed = order.status == "accepted" and failure is None
        status = "delivering"
        message = "Tài xế đã lấy hàng, đang đi giao."
    else:
        allowed = order.status == "delivering" and stop <= drops and stop not in closed
        # Khách yêu cầu đúng thứ tự thì không được giao nhảy cóc
        allowed = allowed and (not order.keep_order or stop == len(closed) + 1)
        if failure is None:
            done = [*done, stop]
            message = f"Đã giao điểm {stop}: {order.stops[stop].address}"
        else:
            failed = [*failed, {"stop": stop, "reason": failure}]
            message = f"Không giao được điểm {stop}. Lý do: {failure}"
        finished = len(done) + len(failed) == drops
        status = "delivering" if not finished else ("completed" if done else "failed")

    moved = False
    if allowed:
        with database.connect() as db:
            moved = db.execute(
                "UPDATE orders SET status = %s, done = %s, failed = %s "
                "WHERE id = %s AND driver_id = %s AND status = %s AND done = %s AND failed = %s",
                (
                    status, Jsonb(done), Jsonb(failed), order_id, driver_id, order.status,
                    Jsonb(order.done), Jsonb([f.model_dump() for f in order.failed]),
                ),
            ).rowcount == 1
            if moved:
                _log(db, order_id, message)
                if status == "completed":
                    _log(db, order_id, "Đơn đã hoàn thành. Hãy đánh giá tài xế nhé.")
                if status in ("completed", "failed"):
                    # Vừa xong một đơn: nhường lượt nổ đơn cho người đang chờ lâu hơn
                    db.execute(
                        "INSERT INTO drivers (driver_id, last_finished_at) VALUES (%s, now()) "
                        "ON CONFLICT (driver_id) DO UPDATE SET last_finished_at = now()",
                        (driver_id,),
                    )
                place = order.stops[stop]
                _save_location(db, driver_id, place.lat, place.lng, place.address)
    if not moved:
        raise ProblemError(409, "Order changed", "Đơn vừa thay đổi, hãy xem lại trạng thái mới.")
    if status == "failed":
        await _return_voucher(order_id)
    return _assigned(driver_id, order_id)


# --------------------------------------------------------------------------- admin


def summary() -> AdminSummary:
    with database.connect() as db:
        counts = db.execute("SELECT status, COUNT(*) AS count FROM orders GROUP BY status").fetchall()
        money = db.execute(
            "SELECT COALESCE(SUM(fee_vnd), 0) AS revenue, COALESCE(SUM(discount_vnd), 0) AS discount "
            "FROM orders WHERE status = 'completed'"
        ).fetchone()
    return AdminSummary(
        orders=_query("ORDER BY id DESC LIMIT 50", ()),
        total=sum(c["count"] for c in counts),
        by_status={c["status"]: c["count"] for c in counts},
        revenue_vnd=money["revenue"],
        discount_vnd=money["discount"],
    )


def tracked(order_id: int) -> dict:
    """Cho tracking-service: ai được xem vị trí tài xế của đơn này."""
    with database.connect() as db:
        row = db.execute(
            "SELECT user_id, driver_id, status FROM orders WHERE id = %s", (order_id,)
        ).fetchone()
    if not row:
        raise ProblemError(404, "Order not found", "Không tìm thấy đơn hàng này.")
    return row
