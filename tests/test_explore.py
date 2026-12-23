import csv
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import eds
import explore

SOURCE = ROOT.parent / "Eds_YellowRiver_1966-2014" / "Eds_YellowRiver_1966-2014.xlsx"


class ExploreTests(unittest.TestCase):
    def setUp(self):
        self.a = [{"站名": "夹河滩", "年份": 2000 + i, "净冲淤面积_m2": i, "河底": i}
                  for i in range(4)]
        self.b = [{"站名": "高村", "年份": 2000 + i, "年径流量(亿m³)": i,
                   "年输沙量(万t)": 1000 * (5 - i), "说明": "全年日序列齐全"}
                  for i in range(4)]

    def match(self, **opts):
        return explore.pair(self.a, self.b, {"site": "夹河滩", "station": "高村", **opts})

    def test_sign_lag_conversion(self):
        r = self.match(lag="1")
        self.assertEqual((len(r["rows"]), len(r["excluded"])), (3, 1))
        self.assertEqual(r["rows"][0]["水沙年份"], 2000)
        self.assertEqual(r["rows"][0]["输沙量_亿t"], 0.5)
        self.assertAlmostEqual(r["stats"][0]["rho"], 1)
        self.assertAlmostEqual(r["stats"][1]["rho"], -1)

    def test_tied_and_constant(self):
        self.b[1]["年径流量(亿m³)"] = 0
        for row in self.b:
            row["年输沙量(万t)"] = 6
        q, s = self.match()["stats"]
        self.assertAlmostEqual(q["rho"], (4.5 / 5) ** .5)
        self.assertIsNone(s["rho"])
        self.assertEqual(s["n"], 4)
        self.assertEqual(self.match(part="河底")["stats"][0]["n"], 3)

    def test_gaps_remarks_partial_and_duplicate(self):
        self.a.pop(1)
        self.a[-1]["备注"] = "跨年折算"
        self.b[0]["流量有效天数"] = 365
        self.b.append(self.b[2])
        result = self.match()
        self.assertFalse(result["rows"])
        for e, expected in zip(result["excluded"], ("366", "缺测", "重复", "跨年")):
            self.assertIn(expected, e["原因"])

    def test_invalid_options(self):
        for kw in ({"station": ""}, {"site": "利津"}, {"lag": 2}, {"part": "累计值"}):
            with self.assertRaises(ValueError):
                self.match(**kw)

    @unittest.skipUnless(SOURCE.is_file(), "当前环境未附原始工作簿")
    def test_workbook(self):
        self.a = eds.read(SOURCE.read_bytes())["rows"]
        with (ROOT / "samples" / "annual.csv").open(encoding="utf-8-sig") as f:
            self.b = list(csv.DictReader(f))
        result = self.match(site="高村", lag=0)
        self.assertEqual((len(result["rows"]), len(result["excluded"])), (30, 19))
        self.assertAlmostEqual(result["stats"][1]["rho"], 0.14396974099)
