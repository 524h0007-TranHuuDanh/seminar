"""Thuật toán thuần, không cần Docker:  python -m unittest discover tests"""

import importlib.util
import sys
import unittest
from datetime import date
from itertools import permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "services"


def load(path: str):
    name = path.replace("/", "_").replace("-", "_").removesuffix(".py")
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


best_order = load("order/app/optimizer.py").best_order
price = load("order/app/pricing.py").price
plan_batches = load("distance-matrix/app/batching.py").plan_batches
motion = load("tracking/app/motion.py")
rules = load("promotion/app/rules.py")
scoring = load("dispatch/app/scoring.py")

VOUCHER = {
    "kind": "percent", "value": 20, "max_discount_vnd": 15_000, "min_fee_vnd": 30_000, "usage_limit": 10,
    "per_user_limit": 1, "vehicle": "bike", "expires_on": date(2030, 1, 1), "active": True,
}


class Units(unittest.TestCase):
    cost = [[((i * 7 + j * 13) % 29) + 1 for j in range(7)] for i in range(7)]

    def total(self, order):
        path = [0, *(i + 1 for i in order)]
        return sum(self.cost[a][b] for a, b in zip(path, path[1:]))

    def test_optimizer_matches_brute_force(self):
        self.assertEqual(self.total(best_order(self.cost)), min(map(self.total, permutations(range(6)))))

    def test_optimizer_picks_up_before_dropping(self):
        # Việc 0 trước 1 và 2, việc 3 trước 4
        requires = [0, 0b1, 0b1, 0, 0b1000, 0]
        allowed = [
            order for order in permutations(range(6))
            if all(requires[i] >> j & 1 == 0 or order.index(j) < order.index(i) for i in order for j in range(6))
        ]
        found = best_order(self.cost, requires)
        self.assertIn(tuple(found), allowed)
        self.assertEqual(self.total(found), min(map(self.total, allowed)))

    def test_price(self):
        self.assertEqual(price("bike", 1.5, 1)["fee_vnd"], 15_000)
        self.assertEqual(price("bike", 5, 3)["fee_vnd"], 15_000 + 15_000 + 10_000)

    def test_batches(self):
        a, b, c, d = (1.0, 1.0), (2.0, 2.0), (3.0, 3.0), (4.0, 4.0)
        full = [(x, y) for x in (a, b, c) for y in (b, c) if x != y]
        self.assertEqual(len(plan_batches(full)), 1)
        # Thêm điểm d: chỉ hỏi cột mới và hàng mới, không hỏi lại ô cũ
        new = [(a, d), (b, d), (c, d), (d, b), (d, c)]
        batches = plan_batches(new)
        self.assertEqual(len(batches), 2)
        self.assertEqual(sum(len(o) * len(t) for o, t in batches), len(new))

    def test_sim_clock(self):
        self.assertEqual(motion.sim_now(1000, 500, 10, 503), 1030)
        self.assertEqual(motion.sim_now(1000, 500, 0, 999), 1000)  # tạm dừng
        self.assertEqual(motion.progress(100, 60, 130), 0.5)
        self.assertEqual((motion.progress(100, 60, 50), motion.progress(100, 60, 999)), (0.0, 1.0))
        self.assertEqual(motion.progress(100, 0, 100), 1.0)

    def test_position_along_path(self):
        path = [[10.0, 106.0], [10.01, 106.0], [10.03, 106.0]]
        here, remaining = motion.split(path, 0.5)
        self.assertAlmostEqual(here[0], 10.015, places=4)
        self.assertEqual(len(remaining), 2)
        self.assertEqual(motion.split(path, 1)[0], path[-1])
        self.assertEqual(motion.split([path[0], path[0]], 0.5)[0], path[0])

    def test_voucher_discount(self):
        self.assertEqual(rules.discount(VOUCHER, 50_000), 10_000)
        self.assertEqual(rules.discount(VOUCHER, 200_000), 15_000)  # chạm trần
        fixed = {**VOUCHER, "kind": "fixed", "value": 40_000}
        self.assertEqual(rules.discount(fixed, 32_000), 32_000)  # không giảm quá cước

    def test_voucher_refusals(self):
        def refused(voucher=VOUCHER, fee=50_000, vehicle="bike", used=0, mine=0):
            return rules.refusal(voucher, fee, vehicle, used, mine, date(2029, 1, 1))

        self.assertIsNone(refused())
        for case in (
            refused(voucher={**VOUCHER, "active": False}),
            refused(voucher={**VOUCHER, "expires_on": date(2028, 12, 31)}),
            refused(fee=20_000),
            refused(vehicle="car"),
            refused(used=10),
            refused(mine=1),
        ):
            self.assertIsNotNone(case)

    def test_dispatch_queue(self):
        settings = {
            "radius_km": 5, "queue_size": 3, "fair_minutes": 30,
            "weights": {"distance": 45, "cancel": 15, "rating": 15, "success": 10, "fairness": 15},
        }

        def driver(name, km, **extra):
            stats = {"completed": 50, "failed": 0, "cancelled": 0, "rating": 5.0, "idle_seconds": None}
            return {"name": name, "km": km, **stats, **extra}

        def names(*drivers, **changes):
            return [d["name"] for d in scoring.build_queue(list(drivers), {**settings, **changes})]

        self.assertEqual(scoring.radii(5, 40), [5, 10, 20, 40])
        self.assertEqual(scoring.radii(5, 3), [5])
        # Chỉ 3 người gần nhất trong bán kính được vào hàng đợi
        self.assertEqual(names(*(driver(n, km) for n, km in zip("abcde", (4, 1, 3, 2, 9)))), ["b", "d", "c"])
        # Cùng quãng đường: người vừa giao xong nhường người đang chờ
        self.assertEqual(names(driver("vua_giao", 1, idle_seconds=0), driver("dang_cho", 1)), ["dang_cho", "vua_giao"])
        # Gần hơn chút nhưng hay huỷ, ít sao thì xếp sau
        careless = driver("hay_huy", 1.0, cancelled=40, rating=3.0)
        self.assertEqual(names(careless, driver("tot", 1.4)), ["tot", "hay_huy"])
        # Admin chỉ tính khoảng cách thì người gần nhất lên đầu
        only = {"distance": 100, "cancel": 0, "rating": 0, "success": 0, "fairness": 0}
        self.assertEqual(names(careless, driver("tot", 1.4), weights=only), ["hay_huy", "tot"])


if __name__ == "__main__":
    unittest.main()
