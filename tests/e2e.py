"""Kiểm tra cả hệ thống qua gateway. Cần `docker compose up` đang chạy.

    python tests/e2e.py

Gọi API bản đồ THẬT (tốn một ít quota). Tài khoản thử tên e2e_* được xoá khi xong.
Dùng tài khoản admin có sẵn để tạo voucher, chỉnh đồng hồ giả lập và cách nổ đơn; cả hai được trả lại như cũ.
Các test khác chạy khi TẮT nổ đơn; riêng test nổ đơn chạy ở Củ Chi để không đụng tài xế đang có.
"""

import json
import subprocess
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
from pathlib import Path

BASE = "http://localhost:8000"
RUN = uuid.uuid4().hex[:6]
PICKUP = {"lat": 10.77254, "lng": 106.69798, "address": "Chợ Bến Thành", "phone": "0911111111"}
FAR = {"lat": 10.8185, "lng": 106.6588, "address": "Sân bay Tân Sơn Nhất"}
NEAR = {"lat": 10.77978, "lng": 106.69902, "address": "Nhà thờ Đức Bà"}
CUCHI = {"lat": 10.97340, "lng": 106.49320, "address": "Thị trấn Củ Chi", "phone": "0911111111"}
CUCHI_DROP = {"lat": 10.98100, "lng": 106.50100, "address": "Gần thị trấn Củ Chi"}


class Client:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(self, path, body=None, method=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            BASE + path, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})}
        )
        try:
            with self.opener.open(request, timeout=60) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, None

    def register(self, name, **extra):
        body = {"username": f"e2e_{name}_{RUN}", "password": "secret1", "full_name": f"e2e {name}", **extra}
        status, user = self.call("/api/auth/register", body)
        assert status == 201, user
        return self


def fee_for(client, pickup, drops, vehicle="truck", optimize=True):
    coords = [{"lat": p["lat"], "lng": p["lng"]} for p in (pickup, *drops)]
    status, quote = client.call("/api/quote", {"pickup": coords[0], "drops": coords[1:], "optimize": optimize})
    assert status == 200, quote
    return next(v for v in quote["vehicles"] if v["vehicle"] == vehicle)["fee_vnd"]


def book(client, pickup, drops, vehicle="truck", optimize=True, **extra):
    fee = fee_for(client, pickup, drops, vehicle, optimize)
    body = {
        "pickup": pickup, "drops": drops, "vehicle": vehicle, "optimize": optimize, "expected_fee_vnd": fee, **extra
    }
    status, order = client.call("/api/orders", body)
    assert status == 201, order
    return order


def sql(database, statement):
    command = ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-d", database]
    result = subprocess.run(
        [*command, "-tAc", statement], cwd=Path(__file__).parent.parent, capture_output=True, text=True, check=True
    )
    return result.stdout.split()


def truck_driver(name):
    return Client().register(name, role="driver", vehicle="truck", phone="0900000009")


def mine(client, order_id):
    return next(o for o in client.call("/api/orders")[1] if o["id"] == order_id)


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = Client()
        status, user = cls.admin.call("/api/auth/login", {"username": "admin", "password": "admin123"})
        assert status == 200, user
        cls.clock = cls.admin.call("/api/tracking/clock")[1]
        # Tắt tự xác nhận để các test bấm tay không bị xe giả lập tranh mất bước
        cls.admin.call("/api/tracking/clock", {"auto": False})
        cls.dispatch = cls.admin.call("/api/admin/dispatch/settings")[1]
        cls.tune(enabled=False)

    @classmethod
    def tune(cls, **changes):
        status, body = cls.admin.call("/api/admin/dispatch/settings", {**cls.dispatch, **changes}, method="PUT")
        assert status == 200, body

    @classmethod
    def tearDownClass(cls):
        cls.admin.call("/api/tracking/clock", {"auto": cls.clock["auto"], "speed": cls.clock["speed"]})
        cls.tune()
        ids = sql("auth_db", f"SELECT id FROM users WHERE username LIKE 'e2e\\_%\\_{RUN}'")
        if ids:
            joined = ",".join(ids)
            placed = sql("order_db", f"SELECT id FROM orders WHERE user_id IN ({joined})")
            if placed:
                sql("dispatch_db", f"DELETE FROM queues WHERE order_id IN ({','.join(placed)})")
            sql("order_db", f"DELETE FROM orders WHERE user_id IN ({joined})")
            sql("order_db", f"DELETE FROM drivers WHERE driver_id IN ({joined})")
            sql("order_db", f"DELETE FROM driver_positions WHERE driver_id IN ({joined})")
            sql("order_db", f"DELETE FROM driver_plans WHERE driver_id IN ({joined})")
            sql("auth_db", f"DELETE FROM users WHERE id IN ({joined})")
        code = f"E2E{RUN.upper()}"
        sql("promotion_db", f"DELETE FROM redemptions WHERE voucher_id IN (SELECT id FROM vouchers WHERE code = '{code}')")
        sql("promotion_db", f"DELETE FROM vouchers WHERE code = '{code}'")

    def test_reject_release_cancel_and_privacy(self):
        customer, stranger = Client().register("a"), Client().register("b")
        first, second = truck_driver("d1"), truck_driver("d2")
        order = book(customer, PICKUP, [NEAR])
        path = f"/api/driver/orders/{order['id']}"

        def offered(driver):
            return next((o for o in driver.call("/api/driver/orders")[1]["available"] if o["id"] == order["id"]), None)

        # Chưa nhận thì không thấy số điện thoại; người khác không đụng được vào đơn
        self.assertEqual(offered(first)["stops"][0]["phone"], "")
        self.assertEqual(stranger.call(f"/api/orders/{order['id']}/cancel", method="POST")[0], 404)
        self.assertEqual(stranger.call(f"/api/tracking/orders/{order['id']}")[0], 404)

        # Từ chối: bắt buộc có lý do, tài xế đó không thấy lại, khách biết lý do
        self.assertEqual(first.call(f"{path}/reject", {"reason": "  "})[0], 422)
        self.assertEqual(first.call(f"{path}/reject", {"reason": "Quá xa"})[0], 204)
        self.assertIsNone(offered(first))
        self.assertEqual(first.call(f"{path}/accept", method="POST")[0], 409)
        self.assertIn("Quá xa", mine(customer, order["id"])["events"][-1]["message"])

        # Nhận rồi bỏ: đơn quay lại hàng chờ
        status, accepted = second.call(f"{path}/accept", method="POST")
        self.assertEqual(status, 200, accepted)
        self.assertEqual(accepted["stops"][0]["phone"], PICKUP["phone"])
        self.assertEqual(second.call(f"{path}/release", {"reason": "Hỏng xe"})[0], 204)
        self.assertEqual(mine(customer, order["id"])["status"], "pending")
        self.assertIsNone(offered(second))

        status, cancelled = customer.call(f"/api/orders/{order['id']}/cancel", {"reason": "Đổi ý"})
        self.assertEqual((status, cancelled["status"]), (200, "cancelled"))
        self.assertEqual(customer.call(f"/api/orders/{order['id']}/rating", {"stars": 5})[0], 409)

    def test_keep_order_failed_stop_and_rating(self):
        customer, driver = Client().register("c"), truck_driver("d3")
        order = book(customer, PICKUP, [FAR, NEAR], optimize=False)
        self.assertEqual(order["stops"][1]["address"], FAR["address"])  # giữ đúng thứ tự nhập
        path = f"/api/driver/orders/{order['id']}"
        self.assertEqual(driver.call(f"{path}/accept", method="POST")[0], 200)
        self.assertEqual(driver.call(f"{path}/advance", {"stop": 0})[0], 409)  # chưa chấp nhận lộ trình
        self.assertEqual(driver.call("/api/driver/trip/start", method="POST")[0], 204)
        self.assertEqual(driver.call(f"{path}/fail", {"stop": 1, "reason": "Sớm quá"})[0], 409)  # chưa lấy hàng
        self.assertEqual(driver.call(f"{path}/advance", {"stop": 0})[0], 200)
        self.assertEqual(customer.call(f"/api/orders/{order['id']}/cancel", method="POST")[0], 409)
        self.assertEqual(driver.call(f"{path}/release", {"reason": "x"})[0], 409)
        self.assertEqual(driver.call(f"{path}/advance", {"stop": 2})[0], 409)  # nhảy cóc

        status, body = driver.call(f"{path}/fail", {"stop": 1, "reason": "Người nhận từ chối"})
        self.assertEqual((status, body["status"]), (200, "delivering"))
        status, body = driver.call(f"{path}/advance", {"stop": 2})
        self.assertEqual((body["status"], body["done"], body["failed"][0]["stop"]), ("completed", [2], 1))

        rating = f"/api/orders/{order['id']}/rating"
        self.assertEqual(customer.call(rating, {"stars": 6})[0], 422)
        status, rated = customer.call(rating, {"stars": 4, "comment": "Nhanh"})
        self.assertEqual((status, rated["driver"]["rating"]), (200, 4.0))
        self.assertEqual(customer.call(rating, {"stars": 5})[0], 409)  # chỉ một lần
        self.assertEqual(driver.call("/api/driver/orders")[1]["reviews"][0]["comment"], "Nhanh")

    def test_voucher_and_price_check(self):
        customer = Client().register("v")
        code = f"E2E{RUN.upper()}"
        voucher = {"code": code, "kind": "fixed", "value": 10_000}
        self.assertEqual(customer.call("/api/admin/vouchers", voucher)[0], 403)
        self.assertEqual(self.admin.call("/api/admin/vouchers", voucher)[0], 201)
        self.assertEqual(self.admin.call("/api/admin/vouchers", voucher)[0], 409)

        fee = fee_for(customer, PICKUP, [NEAR])
        order = {"pickup": PICKUP, "drops": [NEAR], "vehicle": "truck", "expected_fee_vnd": fee}
        self.assertEqual(customer.call("/api/orders", {**order, "expected_fee_vnd": fee - 1000})[0], 409)
        # Mức giảm lệch thì không đặt, và lượt voucher được trả lại
        self.assertEqual(customer.call("/api/orders", {**order, "voucher_code": code})[0], 409)

        discounted = {**order, "voucher_code": code.lower(), "expected_discount_vnd": 10_000}
        status, placed = customer.call("/api/orders", discounted)
        self.assertEqual((status, placed["discount_vnd"]), (201, 10_000), placed)
        self.assertEqual(customer.call("/api/orders", discounted)[0], 409)  # mỗi khách một lượt
        self.assertEqual(customer.call(f"/api/orders/{placed['id']}/cancel", method="POST")[0], 200)
        preview = {"code": code, "fee_vnd": fee, "vehicle": "truck"}
        self.assertEqual(customer.call("/api/vouchers/preview", preview)[1]["discount_vnd"], 10_000)

    def test_simulated_clock_drives_the_order(self):
        customer, driver = Client().register("t"), truck_driver("d4")
        self.assertEqual(customer.call("/api/tracking/clock", {"speed": 1})[0], 403)
        order = book(customer, PICKUP, [NEAR])
        self.admin.call("/api/tracking/clock", {"speed": 0, "auto": False})

        # Chưa đặt vị trí thì không có khoảng cách; đặt rồi thì Distance Matrix trả về cho đơn đang chờ
        self.assertEqual(driver.call("/api/driver/distances")[1]["distances"], [])
        self.assertEqual(driver.call("/api/driver/location", FAR)[0], 204)
        near = {d["order_id"]: d for d in driver.call("/api/driver/distances")[1]["distances"]}
        self.assertGreater(near[order["id"]]["distance_km"], 1)

        self.assertEqual(driver.call(f"/api/driver/orders/{order['id']}/accept", method="POST")[0], 200)
        _, plan = driver.call("/api/driver/trip")
        self.assertEqual(plan["start"]["lat"], FAR["lat"])  # tính từ chỗ tài xế
        time.sleep(2)
        self.assertIsNone(customer.call(f"/api/tracking/orders/{order['id']}")[1]["driver"])  # xe chưa chạy
        self.assertEqual(driver.call("/api/driver/trip/start", method="POST")[0], 204)
        self.assertEqual(driver.call("/api/driver/location", NEAR)[0], 409)

        def seen():
            return customer.call(f"/api/tracking/orders/{order['id']}")[1]["driver"]

        def wait(check):
            for _ in range(30):
                value = check()
                if value:
                    return value
                time.sleep(1)
            self.fail("hết giờ chờ")

        start = wait(seen)
        self.assertTrue(start["heading_here"])
        self.assertAlmostEqual(start["lat"], FAR["lat"], places=2)  # xuất phát từ vị trí đã đặt
        self.assertGreater(start["eta_seconds"], 0)
        time.sleep(2)
        self.assertEqual(seen()["lat"], start["lat"])  # đồng hồ dừng thì xe đứng yên

        # Bật tự xác nhận rồi tua 1 giờ: lấy hàng và giao xong
        self.admin.call("/api/tracking/clock", {"auto": True})
        self.admin.call("/api/tracking/clock", {"skip_minutes": 60})
        wait(lambda: mine(customer, order["id"])["status"] == "completed")
        self.assertIsNone(seen())
        self.admin.call("/api/tracking/clock", {"auto": False})

    def test_dispatch_offers_nearest_then_next(self):
        # Tạm tắt các tài xế xe tải đang có (vd tài xế mẫu rải khắp thành phố) để không chen vào hàng đợi
        others = [d["id"] for d in self.admin.call("/api/admin/drivers")[1] if d["vehicle"] == "truck" and d["online"]]

        def switch(online):
            for other in others:
                self.admin.call(f"/api/admin/drivers/{other}", {"online": online}, method="PUT")

        switch(False)
        self.addCleanup(switch, True)
        tuned = {"offer_seconds": 15, "radius_km": 5, "max_radius_km": 5, "queue_size": 3, "max_active": 1}
        self.tune(enabled=True, bot_seconds=1, **tuned)
        self.addCleanup(self.tune, enabled=False)
        customer, stranger = Client().register("n"), Client().register("m")
        near, further, bot = truck_driver("g1"), truck_driver("g2"), truck_driver("g3")

        def driver_id(name):
            listing = self.admin.call("/api/admin/drivers")[1]
            return next(d["id"] for d in listing if d["username"] == f"e2e_{name}_{RUN}")

        def update(name, **changes):
            status, body = self.admin.call(f"/api/admin/drivers/{driver_id(name)}", changes, method="PUT")
            self.assertEqual(status, 204, body)

        def spot(offset):
            return {"lat": CUCHI["lat"] + offset, "lng": CUCHI["lng"], "address": "Củ Chi"}

        # Tài xế duy nhất ở cách ~9 km: ngoài bán kính thường, chỉ được mời khi cho phép nới
        update("g1", location=spot(0.08))
        far = book(customer, CUCHI, [CUCHI_DROP])

        def seen_by_near():
            return any(o["id"] == far["id"] for o in near.call("/api/driver/orders")[1]["available"])

        time.sleep(3)
        self.assertFalse(seen_by_near())
        self.tune(enabled=True, bot_seconds=1, **{**tuned, "max_radius_km": 40})
        for _ in range(20):
            if seen_by_near():
                break
            time.sleep(1)
        self.assertTrue(seen_by_near())
        customer.call(f"/api/orders/{far['id']}/cancel", method="POST")
        self.tune(enabled=True, bot_seconds=1, **tuned)

        update("g1", location=spot(0.001))
        update("g2", location=spot(0.012), plate="51C-123.45", vehicle_model="Suzuki Carry")
        self.assertEqual(customer.call("/api/admin/drivers")[0], 403)
        query = urllib.parse.urlencode({"lat": CUCHI["lat"], "lng": CUCHI["lng"], "vehicle": "truck"})
        self.assertGreaterEqual(len(customer.call(f"/api/dispatch/nearby?{query}")[1]["drivers"]), 2)

        order = book(customer, CUCHI, [CUCHI_DROP])
        path = f"/api/driver/orders/{order['id']}"

        def offered(driver):
            return any(o["id"] == order["id"] for o in driver.call("/api/driver/orders")[1]["available"])

        def wait(check):
            for _ in range(40):
                value = check()
                if value:
                    return value
                time.sleep(1)
            self.fail("hết giờ chờ")

        # Người gần nhất được mời trước; người chưa được mời không nhận chen được
        wait(lambda: offered(near))
        self.assertFalse(offered(further))
        self.assertEqual(further.call(f"{path}/accept", method="POST")[0], 409)

        self.assertEqual(near.call(f"{path}/reject", {"reason": "Bận"})[0], 204)
        wait(lambda: offered(further))
        queues = self.admin.call("/api/admin/dispatch/queues")[1]
        entries = next(q for q in queues if q["order_id"] == order["id"])["entries"]
        self.assertEqual([e["status"] for e in entries], ["rejected", "offered"])
        self.assertLess(entries[0]["km"], entries[1]["km"])

        status, accepted = further.call(f"{path}/accept", method="POST")
        self.assertEqual(status, 200, accepted)
        self.assertEqual(accepted["driver"]["plate"], "51C-123.45")
        card = customer.call(f"/api/orders/{order['id']}/driver")[1]
        self.assertEqual((card["plate"], card["vehicle_model"]), ("51C-123.45", "Suzuki Carry"))
        self.assertNotIn("cancel_rate", card)
        self.assertEqual(stranger.call(f"/api/orders/{order['id']}/driver")[0], 404)

        # Bỏ đơn: tính vào tỉ lệ huỷ, đơn nổ tiếp cho người khác (ở đây là tài xế giả lập)
        self.assertEqual(further.call(f"{path}/release", {"reason": "Hỏng xe"})[0], 204)
        listing = self.admin.call("/api/admin/drivers")[1]
        self.assertEqual(next(d for d in listing if d["id"] == driver_id("g2"))["cancelled"], 1)
        self.admin.call("/api/tracking/clock", {"speed": 1, "auto": False})
        update("g3", location=spot(0.002), behavior="accept")
        wait(lambda: mine(customer, order["id"])["status"] == "accepted")
        self.assertFalse(offered(bot))
        # Tài xế giả lập tự xác nhận lấy/giao dù tự xác nhận chung đang tắt
        wait(lambda: customer.call(f"/api/tracking/orders/{order['id']}")[1]["driver"])
        self.admin.call("/api/tracking/clock", {"skip_minutes": 60})
        wait(lambda: mine(customer, order["id"])["status"] == "completed")

    def test_gateway_protects_services(self):
        anonymous = Client()
        for path in ("/api/places/autocomplete?q=a", "/api/geocode?address=a", "/api/map/config", "/api/orders"):
            self.assertEqual(anonymous.call(path)[0], 401, path)
        # Tự gắn header danh tính không qua mặt được gateway
        forged = {"X-User-Id": "1", "X-User-Role": "customer"}
        self.assertEqual(anonymous.call("/api/orders", headers=forged)[0], 401)
        # Đường nội bộ không mở ra ngoài
        for path in ("/api/internal/users/1", "/internal/users/1", "/verify", "/legs", "/internal/journeys"):
            self.assertEqual(anonymous.call(path)[0], 404, path)

    def test_map_services(self):
        client = Client().register("maps")
        status, found = client.call("/api/places/autocomplete?" + urllib.parse.urlencode({"q": "Landmark 81"}))
        self.assertEqual(status, 200, found)
        place = urllib.parse.urlencode({"place_id": found[0]["place_id"]})
        self.assertEqual(client.call(f"/api/places/detail?{place}")[0], 200)
        status, address = client.call("/api/geocode?latlng=10.77254,106.69798")
        self.assertEqual(status, 200, address)
        self.assertEqual(client.call("/api/map/config")[0], 200)
        status, route = client.call("/api/route", {"stops": [PICKUP, NEAR, FAR], "vehicle": "bike"})
        self.assertEqual(status, 200, route)
        self.assertGreater(len(route["path"]), 2)

    def test_order_and_batched_trip(self):
        customer = Client().register("khach")
        driver = Client().register("taixe", role="driver", vehicle="truck", phone="0900000009")

        order = book(customer, PICKUP, [FAR, NEAR])
        self.assertEqual([s["address"] for s in order["stops"]][1], NEAR["address"])  # gần trước
        ids = [order["id"]] + [book(customer, PICKUP, [NEAR])["id"] for _ in range(4)]

        self.assertEqual(driver.call("/api/orders")[0], 403)
        # Bấm nhận 5 đơn CÙNG LÚC: đúng 3 đơn thành công
        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(lambda i: driver.call(f"/api/driver/orders/{i}/accept", method="POST"), ids))
        self.assertEqual(sorted(status for status, _ in results), [200, 200, 200, 409, 409])
        accepted = [body for status, body in results if status == 200]
        self.assertEqual(accepted[0]["driver"]["phone"], "0900000009")

        status, plan = driver.call("/api/driver/trip?mode=time")
        self.assertEqual(status, 200, plan)
        seen = set()
        for step in plan["steps"]:
            if step["stop"]:
                self.assertIn(step["order_id"], seen)  # lấy hàng trước khi giao
            seen.add(step["order_id"])

        self.assertEqual(driver.call("/api/driver/trip/start", method="POST")[0], 204)
        for step in plan["steps"]:
            status, body = driver.call(f"/api/driver/orders/{step['order_id']}/advance", {"stop": step["stop"]})
            self.assertEqual(status, 200, body)
        status, board = driver.call("/api/driver/orders")
        self.assertEqual((board["active"], board["completed_count"]), ([], 3))
        done = accepted[0]["id"]
        self.assertEqual(customer.call(f"/api/orders/{done}/cancel", method="POST")[0], 409)

        self.assertEqual(customer.call("/api/auth/logout", method="POST")[0], 204)
        self.assertEqual(customer.call("/api/orders")[0], 401)


if __name__ == "__main__":
    unittest.main()
