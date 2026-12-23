import json
import unittest
from datetime import date
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sections


BEFORE, AFTER = "2000-10-12", "2001-10-12"
PAIR = {"before": BEFORE, "after": AFTER, "confirmed": True}


def records(a, b, sid="S1", km=None):
    return [dict(zip(sections.SECTION_COLUMNS, [sid, t, x, z, "1985", "模拟", km]))
            for t, profile in [(BEFORE, a), (AFTER, b)] for x, z in profile]


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.rows = records([(0, 2), (10, 2)], [(0, 1), (10, 3)])

    def test_zero_net_separate_triangles(self):
        result = sections.analyze(self.rows, PAIR)
        s = result["sections"][0]
        self.assertEqual((s["plus"], s["minus"], s["mean"], s["net"]), (2.5, -2.5, 0, 0))
        self.assertEqual(s["points"][1], [5, 2, 2])
        self.assertFalse(s["clipped"])
        self.assertTrue(result["demo"])
        self.assertIsNone(result["volume"])
        json.dumps(result, allow_nan=False)

    def test_irregular_overlap_and_excluded_date(self):
        a = [(-2, 0), (0, 1), (1, 2), (4, 2), (6, 1)]
        b = [(0, 1), (2, 3), (5, 3)]
        rows = records(a, b)
        rows.append(dict(rows[0], 测次日期=date(2002, 10, 2), 高程_m=98))
        r = sections.analyze(rows[::-1], PAIR)["sections"][0]
        self.assertEqual([p[0] for p in r["points"]], [0, 1, 2, 4, 5])
        self.assertEqual((r["left"], r["right"], r["length"]), (0, 5, 5))
        self.assertTrue(r["clipped"])
        self.assertAlmostEqual(r["net"], 3.75)
        self.assertAlmostEqual(r["mean"], 0.75)
        with self.assertRaisesRegex(ValueError, "控制范围"):
            sections.analyze([dict(row, 里程_km=0) for row in rows] + records(a, a, "S2", 3),
                             dict(PAIR, volume=True))

    def test_irregular_distance_volume(self):
        a = [(0, 2), (5, 2)]
        up = records(a, [(0, 4), (1, 4), (5, 4)], "S3", "0")
        mid = records(a, [(0, 6), (5, 6)], "S2", 1.5)
        end = records(a, [(0, -4), (5, -4)], "S1", "3.5")
        r = sections.analyze(mid + end + up, dict(PAIR, volume=True))
        self.assertEqual([s["net"] for s in r["sections"]], [10, 20, -30])
        self.assertEqual(r["volume"], 15 * 1500 - 5 * 2000)
        self.assertEqual(len(r["intervals"]), 2)
        self.assertIsNone(sections.analyze(mid + up, PAIR)["volume"])
        for invalid in [up, up + [dict(row, 里程_km=0) for row in mid], mid + self.rows]:
            with self.assertRaises(ValueError):
                sections.analyze(invalid, dict(PAIR, volume=True))

    def test_reject_inconsistent_fields(self):
        for key, value in [("高程基准", "1956"), ("高程_m", "nan"), ("来源", "未标记表"),
                           ("高程_m", "-9999"), ("起点距_m", ""), ("测次日期", "2020-13-15"),
                           ("里程_km", "inf")]:
            with self.subTest(k=key), self.assertRaises(ValueError):
                sections.analyze([dict(self.rows[0], **{key: value})] + self.rows[1:], PAIR)
        for bad in [self.rows + self.rows[:1], self.rows[1:], self.rows[:2],
                    records([(0, 1), (5, 1)], [(5, 3), (11, 5)]),
                    [dict(row, 里程_km=i) for i, row in enumerate(self.rows)]]:
            with self.assertRaises(ValueError):
                sections.analyze(bad, PAIR)
        for opt in [dict(PAIR, confirmed="false"), dict(PAIR, before=AFTER), dict(PAIR, after=BEFORE)]:
            with self.assertRaises(ValueError):
                sections.analyze(self.rows, opt)

    def test_independent_scalar_integral(self):
        rng = np.random.default_rng(35)
        for _ in range(12):
            profiles = []
            for count in (7, 13):
                x = np.r_[0, np.sort(10*rng.random(count)), 10]
                y = rng.normal(0, 1, len(x))
                profiles.append(list(zip(x, y)))
            s = sections.analyze(records(*profiles), PAIR)["sections"][0]
            def integral(points):
                return sum((z1 + z0)*(x1 - x0)/2 for (x0, z0), (x1, z1) in zip(points, points[1:]))
            self.assertAlmostEqual(s["net"], integral(profiles[1]) - integral(profiles[0]))
            self.assertGreaterEqual(s["plus"], 0)
            self.assertLessEqual(s["minus"], 0)


class ModelTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(50)
        self.rows = []
        for yr in range(2000, 2012):
            for sid in ("S1", "S2", "S3"):
                q, s, w, b = rng.uniform(10, 20), rng.uniform(0, 1), rng.uniform(40, 50), rng.normal(0, 4)
                target = 0.02*q - 0.01*w + 0.12*s - 0.5*b
                self.rows.append(dict(zip(sections.MODEL_COLUMNS, [sid, yr, q, s, w, b, target, "模拟"])))

    def test_time_split_and_metrics(self):
        r = sections.model(self.rows[::-1], {"split": "2009"})
        self.assertTrue(r["demo"])
        self.assertEqual((r["train_n"], r["test_n"]), (27, 9))
        self.assertEqual(r["train_years"], [2000, 2008])
        self.assertEqual(r["test_years"], [2009, 2011])
        self.assertEqual(len(r["coefficients"]), 7)
        self.assertLess(r["mae_rs"], r["mae_base"])
        self.assertGreater(r["improvement_pct"], 0)
        self.assertAlmostEqual(r["mae_zero"], sum(abs(x["平均床面高程变化_m"]) for x in self.rows[-9:])/9)
        self.assertAlmostEqual(r["mae_rs"], sum(p["加入遥感绝对误差_m"] for p in r["predictions"])/9)
        self.assertAlmostEqual(r["improvement"], r["mae_base"] - r["mae_rs"])
        json.dumps(r, allow_nan=False)

    def test_no_leakage(self):
        r1 = sections.model(self.rows, {"split": 2009})
        for row in self.rows[-9:]:
            row["平均床面高程变化_m"] = 123.45
        r2 = sections.model(self.rows, {"split": 2009})
        self.assertNotEqual(r1["mae_base"], r2["mae_base"])
        for a, b in zip(r1["predictions"], r2["predictions"]):
            self.assertEqual(a["加入遥感_m"], b["加入遥感_m"])
        self.rows[-1]["径流量_亿m3"] *= 100
        self.assertEqual(r1["coefficients"], sections.model(self.rows, {"split": 2009})["coefficients"])

    def test_water_sediment_units(self):
        raw = sections.model(self.rows, {"split": 2009})
        for rec in self.rows:
            rec["年输沙量(万t)"] = rec.pop("输沙量_亿t") * 10000
            rec["年径流量(亿m³)"] = rec.pop("径流量_亿m3")
        converted = sections.model(self.rows, {"split": 2009})
        self.assertAlmostEqual(raw["mae_rs"], converted["mae_rs"])
        self.assertAlmostEqual(raw["coefficients"][1]["训练均值"], converted["coefficients"][1]["训练均值"])
        self.rows[0]["年输沙量(万t)"] = ""
        with self.assertRaisesRegex(ValueError, "年序列完整性"):
            sections.model(self.rows, {"split": 2009})
        self.rows[0]["输沙量_亿t"] = 1
        with self.assertRaisesRegex(ValueError, "请仅保留一列"):
            sections.model(self.rows, {"split": 2009})

    def test_invalid_model(self):
        for split in [2002, 2011, 2012, 2008.5, None]:
            with self.assertRaises(ValueError):
                sections.model(self.rows, {"split": split})
        for rows in [self.rows + self.rows[:1], [dict(x, 径流量_亿m3=3) for x in self.rows],
                     [dict(x, 平均床面高程变化_m=3) for x in self.rows],
                     self.rows[:-1] + [dict(self.rows[-1], 断面编号="未见站")],
                     self.rows[:-1] + [dict(self.rows[-1], 来源="实测")],
                     self.rows[:-1] + [dict(self.rows[-1], 输沙量_亿t=-1)]]:
            with self.assertRaises(ValueError):
                sections.model(rows, {"split": 2009})


if __name__ == "__main__":
    unittest.main()
