"""Quản lý tài xế cho admin, và tài xế gần một điểm cho khách xem trước khi đặt."""

import asyncio
import random
from math import cos, pi, radians, sin, sqrt

from app import clients, engine, scoring
from app.schemas import DriverForm, NewDriver, Seed
from common.errors import ProblemError

_PROFILE = ("full_name", "phone", "vehicle", "plate", "vehicle_model", "vehicle_color")

_NAMES = (
    "Nguyễn Văn An", "Trần Minh Bảo", "Lê Quốc Cường", "Phạm Thị Dung", "Hoàng Đức Duy",
    "Võ Thành Đạt", "Đặng Ngọc Hà", "Bùi Gia Huy", "Đỗ Anh Khoa", "Ngô Thanh Long",
    "Dương Hải Nam", "Lý Kim Ngân", "Huỳnh Tấn Phát", "Phan Hồng Quân", "Vũ Nhật Quang",
    "Mai Xuân Sơn", "Tạ Minh Tâm", "Cao Bích Thảo", "Trịnh Công Toàn", "Lâm Quang Vinh",
)
_MODELS = {
    "bike": ("Honda Wave Alpha", "Honda Vision", "Yamaha Sirius", "Honda Air Blade", "Yamaha Exciter"),
    "car": ("Toyota Vios", "Hyundai Accent", "VinFast VF 5", "Kia Morning"),
    "truck": ("Suzuki Carry", "Hyundai Porter", "Thaco Towner"),
}
_COLORS = ("Đỏ", "Đen", "Trắng", "Xanh", "Xám")
# Tâm gần đúng của các quận, huyện TP.HCM (địa giới trước khi sáp nhập năm 2025)
_AREAS = (
    (10.7757, 106.7004),  # Quận 1
    (10.7844, 106.6844),  # Quận 3
    (10.7579, 106.7013),  # Quận 4
    (10.7540, 106.6634),  # Quận 5
    (10.7480, 106.6352),  # Quận 6
    (10.7340, 106.7217),  # Quận 7
    (10.7241, 106.6286),  # Quận 8
    (10.7746, 106.6680),  # Quận 10
    (10.7629, 106.6501),  # Quận 11
    (10.8671, 106.6413),  # Quận 12
    (10.8106, 106.7091),  # Bình Thạnh
    (10.8387, 106.6653),  # Gò Vấp
    (10.7991, 106.6802),  # Phú Nhuận
    (10.8015, 106.6526),  # Tân Bình
    (10.7918, 106.6276),  # Tân Phú
    (10.7653, 106.6037),  # Bình Tân
    (10.8497, 106.7537),  # Thủ Đức
    (10.7872, 106.7498),  # Quận 2 cũ
    (10.8428, 106.8287),  # Quận 9 cũ
    (10.6877, 106.5939),  # Bình Chánh
    (10.8863, 106.5923),  # Hóc Môn
    (10.9733, 106.4932),  # Củ Chi
    (10.6957, 106.7394),  # Nhà Bè
    (10.4114, 106.9545),  # Cần Giờ
)


async def listing() -> list[dict]:
    profiles = await clients.drivers()
    state = await clients.order_state([p["id"] for p in profiles])
    config = engine.settings()
    result = []
    for profile in profiles:
        info = state["drivers"][str(profile["id"])]
        finished = info["completed"] + info["failed"]
        accepted = finished + info["cancelled"]
        # Điểm hồ sơ (không tính khoảng cách): để admin so các tài xế với nhau
        values = scoring.parts(info, 0, config.radius_km, config.fair_minutes)
        values.pop("distance")
        result.append(
            {
                **profile,
                **info,
                "success_rate": info["completed"] / finished if finished else None,
                "cancel_rate": info["cancelled"] / accepted if accepted else None,
                "profile_score": scoring.score(values, config.weights.model_dump()),
            }
        )
    return result


async def _apply(driver_id: int, form: DriverForm) -> None:
    given = form.model_dump(exclude_unset=True, exclude={"username", "password"})
    profile = {k: v for k, v in given.items() if k in _PROFILE and v is not None}
    work = {k: v for k, v in given.items() if k not in _PROFILE}
    if "vehicle" in profile:
        info = (await clients.order_state([driver_id]))["drivers"][str(driver_id)]
        current = (await clients.call("GET", f"{clients.AUTH_URL}/internal/users/{driver_id}"))["vehicle"]
        if profile["vehicle"] != current and info["active_orders"]:
            raise ProblemError(409, "Driver busy", "Tài xế đang có đơn, chưa đổi được loại xe.")
    # Việc có thể bị từ chối (đổi vị trí khi đang chạy) làm trước, để không sửa dở dang
    if work:
        await clients.call("PUT", f"{clients.ORDER_URL}/internal/drivers/{driver_id}", json=work)
    if profile:
        await clients.call("PATCH", f"{clients.AUTH_URL}/internal/drivers/{driver_id}", json=profile)


async def update(driver_id: int, form: DriverForm) -> None:
    if not any(p["id"] == driver_id for p in await clients.drivers()):
        raise ProblemError(404, "Driver not found", "Không tìm thấy tài xế.")
    await _apply(driver_id, form)


async def create(form: NewDriver) -> dict:
    body = form.model_dump(include={"username", "password", *_PROFILE}, exclude_none=True)
    created = await clients.call("POST", f"{clients.AUTH_URL}/internal/drivers", json=body)
    work = form.model_dump(exclude_unset=True, exclude={"username", "password", *_PROFILE})
    if work:
        await clients.call("PUT", f"{clients.ORDER_URL}/internal/drivers/{created['id']}", json=work)
    return {"id": created["id"]}


async def _address(lat: float, lng: float) -> str:
    """Reverse geocoding: để vị trí giả lập hiện thành địa chỉ đọc được."""
    try:
        place = await clients.call("GET", f"{clients.GEOCODING_URL}/api/geocode", params={"latlng": f"{lat},{lng}"})
        return place["formatted_address"][:300]
    except ProblemError:
        return f"{lat}, {lng}"


def _name(number: int) -> str:
    """Ghép họ đệm và tên lệch nhau theo vòng, để vài chục tài xế không trùng tên."""
    cycle, index = divmod(number - 1, len(_NAMES))
    family = _NAMES[index].rsplit(" ", 1)[0]
    given = _NAMES[(index + 7 * cycle) % len(_NAMES)].rsplit(" ", 1)[1]
    return f"{family} {given}"


def _around(lat: float, lng: float, spread_km: float) -> tuple[float, float]:
    """Một điểm ngẫu nhiên, rải đều trong hình tròn bán kính spread_km."""
    distance, angle = spread_km * sqrt(random.random()), random.random() * 2 * pi
    return (
        round(lat + distance * cos(angle) / 111.32, 5),
        round(lng + distance * sin(angle) / (111.32 * cos(radians(lat))), 5),
    )


def _plan(body: Seed) -> list[tuple[str, float, float]]:
    """(loại xe, vĩ độ, kinh độ) cho taixe01, taixe02... theo thứ tự."""
    if not body.city:
        return [(body.vehicle, *_around(body.lat, body.lng, body.spread_km)) for _ in range(body.count)]
    # Mỗi khu vực 2 xe máy và 1 ô tô hoặc 1 xe tải. Xe máy đứng trước để taixe01.. vẫn là xe máy
    wanted = [("bike", area) for _ in range(2) for area in _AREAS]
    wanted += [("car", area) for area in _AREAS[::2]]
    wanted += [("truck", area) for area in _AREAS[1::2]]
    # Cần Giờ cách sông, xe nơi khác sang quá xa: cho thêm một ô tô tại chỗ
    wanted += [("car", _AREAS[-1])]
    return [(vehicle, *_around(lat, lng, 1.2)) for vehicle, (lat, lng) in wanted]


async def seed(body: Seed) -> dict:
    """Tạo (hoặc dời chỗ) các tài khoản taixe01, taixe02... Mật khẩu taixe123."""
    existing = {p["username"]: p for p in await clients.drivers()}
    limit = asyncio.Semaphore(4)  # vài người một lúc, không dồn nhà cung cấp bản đồ

    async def one(number: int, vehicle: str, lat: float, lng: float) -> str:
        username = f"taixe{number:02d}"
        async with limit:
            place = {"lat": lat, "lng": lng, "address": await _address(lat, lng)}
            if username in existing:
                changes = DriverForm(online=True, behavior=body.behavior, location=place, vehicle=vehicle)
                try:
                    await _apply(existing[username]["id"], changes)
                    return "moved"
                except ProblemError:
                    return "busy"  # đang chạy chuyến thì để yên
            completed = random.randint(10, 200)
            plate = f"59{random.choice('ABCDEFGH')}{random.randint(1, 9)}-{random.randint(100, 999)}.{random.randint(10, 99)}"
            await create(
                NewDriver(
                    username=username,
                    password="taixe123",
                    full_name=_name(number),
                    phone=f"09{random.randint(0, 99_999_999):08d}",
                    vehicle=vehicle,
                    plate=plate,
                    vehicle_model=random.choice(_MODELS[vehicle]),
                    vehicle_color=random.choice(_COLORS),
                    online=True,
                    behavior=body.behavior,
                    location=place,
                    base_completed=completed,
                    base_failed=random.randint(0, completed // 10),
                    base_cancelled=random.randint(0, completed // 8),
                    base_rating=round(random.uniform(3.8, 5.0), 1),
                    base_rating_count=random.randint(3, completed),
                )
            )
            return "created"

    done = await asyncio.gather(*(one(number, *spot) for number, spot in enumerate(_plan(body), start=1)))
    return {key: done.count(key) for key in ("created", "moved", "busy")}


async def nearby(lat: float, lng: float, vehicle: str) -> dict:
    """Tài xế đang rảnh quanh điểm lấy hàng. Không lộ danh tính, vị trí làm tròn ~100 m."""
    config = engine.settings()
    profiles = [p for p in await clients.drivers() if p["vehicle"] == vehicle]
    state = await clients.order_state([p["id"] for p in profiles])
    here = {"lat": lat, "lng": lng}
    places = sorted(
        (info["location"] for info in state["drivers"].values() if engine.free(info, 1, config)),
        key=lambda place: engine.straight_km(place, here),
    )
    for radius in scoring.radii(config.radius_km, config.max_radius_km):
        near = [p for p in places if engine.straight_km(p, here) <= radius][: engine.SHORTLIST]
        if not near:
            continue
        origins = [(round(p["lat"], 5), round(p["lng"], 5)) for p in near]
        legs, _ = await clients.road_distances(origins, (round(lat, 5), round(lng, 5)), vehicle)
        found = [
            {
                "lat": round(place["lat"], 3),
                "lng": round(place["lng"], 3),
                "distance_km": round(leg[0] / 1000, 1),
                "minutes": max(1, round(leg[1] / 60)),
            }
            for place, leg in zip(near, legs)
            if leg and leg[0] / 1000 <= radius
        ]
        if found:
            return {"drivers": sorted(found, key=lambda d: d["distance_km"]), "radius_km": radius}
    return {"drivers": [], "radius_km": config.max_radius_km}
