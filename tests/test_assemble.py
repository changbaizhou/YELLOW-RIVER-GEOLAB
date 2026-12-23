import csv
from pathlib import Path
import sys
import unittest

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import assemble
import sections


class AssembleTests(unittest.TestCase):
    def setUp(self):
        self.xs = [dict(zip(sections.SECTION_COLUMNS, ["A", day, x, z, "1985", "断面册", 5]))
                   for day, z in [("2020-01-01", 3), ("2021-01-01", 3.5)] for x in [0, 600]]
        self.widths = [dict(zip(assemble.WIDTH_COLUMNS, ["A", day, w, "甲", "遥感图"]))
                       for day, w in [("2020-01-01", 470), ("2021-01-01", 450)]]
        self.hydro = [{"站名": "甲", "年份": 2020, "年径流量(亿m³)": 88,
                       "年输沙量(万t)": 7400, "输沙有效天数": 366},
                      {"站名": "甲", "年份": 2021, "年径流量(亿m³)": 77,
                       "年输沙量(亿t)": 0.91}]

    def run_case(self, **opts):
        return assemble.build(self.xs, self.hydro, self.widths, {"confirmed": True, **opts})

    def reject(self, reason):
        result = self.run_case()
        self.assertEqual(result["rows"], [])
        self.assertTrue(any(reason in row["原因"] for row in result["excluded"]), result)

    def test_jan1_leap_year_and_tonnes(self):
        row, = self.run_case()["rows"]
        self.assertEqual(list(row), sections.MODEL_COLUMNS)
        self.assertEqual(list(row.values())[:-1], ["A", 2020, 88, 0.74, 470, -20, 0.5])
        self.hydro[0]["输沙有效天数"] = 365
        self.reject("366天")

    def test_dec31_matches_end_year(self):
        for row in self.xs + self.widths:
            row["测次日期"] = row["测次日期"][:5] + "12-31"
        self.reject("年界")
        row, = self.run_case(boundary="12-31")["rows"]
        self.assertEqual(list(row.values())[1:4], [2021, 77, 0.91])

    def test_strict_dates(self):
        self.xs[-1]["测次日期"] = self.xs[-2]["测次日期"] = "2022-01-01"
        self.reject("跨越缺测年")
        self.xs[-1]["测次日期"] = self.xs[-2]["测次日期"] = "2021-01-02"
        self.reject("年界")
        with self.assertRaises(ValueError):
            self.run_case(confirmed=False)
        with self.assertRaises(ValueError):
            self.run_case(boundary="01-02")

    def test_missing_and_ambiguous_records(self):
        self.hydro.append(self.hydro[0].copy())
        self.reject("重复")
        self.hydro.pop()
        self.hydro[0]["年输沙量(亿t)"] = 0.8
        self.reject("唯一")
        self.hydro.pop(0)
        self.reject("同站")

    def test_width_and_station(self):
        self.widths.append(self.widths[0].copy())
        self.reject("重复")
        self.widths.pop()
        self.widths[0]["站名"] = "乙"
        self.reject("配流站")
        self.widths.pop()
        self.reject("缺少")

    def test_datum_control_and_source(self):
        self.xs[0]["高程基准"] = "其他"
        self.reject("高程基准")
        self.xs[0]["高程基准"] = "1985"
        self.xs[0]["起点距_m"] = 2
        self.reject("控制范围")
        self.xs[0]["起点距_m"] = 0
        self.widths[0]["来源"] = "模拟"
        self.reject("模拟")

    def test_sample_end_to_end(self):
        tables = []
        for name in ("xs", "annual", "widths"):
            with (BASE / "samples" / f"assemble_{name}.csv").open(encoding="utf-8-sig") as f:
                tables.append(list(csv.DictReader(f)))
        result = assemble.build(*tables, {"confirmed": True})
        self.assertEqual(result["excluded"], [])
        model = sections.model(result["rows"], {"split": 2018})
        self.assertTrue(model["demo"])
        self.assertEqual((model["train_n"], model["test_n"]), (16, 8))
        tables[2][1]["水面宽_m"] = ""
        result = assemble.build(*tables, {"confirmed": True})
        self.assertEqual((len(result["rows"]), len(result["excluded"])), (22, 2))
