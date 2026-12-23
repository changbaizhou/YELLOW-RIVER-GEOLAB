import datetime as dt
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hub


def daily(date="2024-05-02", q=500, c=2, rate=None, station="高村"):
    return {"站名": station, "日期": date, "流量(m³/s)": q, "含沙量(kg/m³)": c, "输沙率(t/s)": rate}


def scene(date="2024-05-02", cloud=20):
    return {"影像ID": "模拟", "日期": date, "云量(%)": cloud}


class HydroTests(unittest.TestCase):
    def test_daily_conversion_and_missing_dates(self):
        row = hub.annual([daily(), daily("2024-05-03", rate=2)])[0]
        self.assertEqual(row["年径流量(亿m³)"], "")
        self.assertEqual(row["年输沙量(万t)"], "")
        self.assertEqual(row["全年天数"], 366)
        self.assertEqual(row["有效日径流量(亿m³)"], 0.864)
        self.assertEqual(row["有效日输沙量(万t)"], 25.92)
        self.assertIn("1天按", row["说明"])
        json.dumps(row, allow_nan=False)

    def test_years_and_stations(self):
        leap = [daily(dt.date(2024, 1, 1) + dt.timedelta(days=k), rate=1) for k in range(366)]
        all_rows = hub.annual(leap + [daily("2023/12/31"), daily(station="孙口")])
        self.assertEqual(len(all_rows), 3)
        result = next(r for r in all_rows if r["流量有效天数"] == 366)
        self.assertEqual(result["年径流量(亿m³)"], 158.112)
        self.assertEqual(result["年输沙量(万t)"], 3162.24)
        self.assertEqual(result["说明"], "全年日序列齐全")

    def test_invalid_and_duplicate(self):
        invalid = [[daily(), daily("2024年5月2日")], [daily("2023-02-29")],
                   [daily(q=-8)], [daily(q="inf")], [daily(station="")], [],
                   [{"站名": "高村", "日期": "2024-01-01", "流量(L/s)": 85}]]
        for case in invalid:
            with self.subTest(case=case), self.assertRaises(ValueError):
                hub.annual(case)

    def test_zero_valid_separate_counts(self):
        row = hub.annual([daily(q=0), daily("20240503", q="-9999", rate=3)])[0]
        self.assertEqual(row["流量有效天数"], 1)
        self.assertEqual(row["输沙有效天数"], 2)
        self.assertEqual(row["有效日径流量(亿m³)"], 0)
        self.assertEqual(row["有效日输沙量(万t)"], 25.92)

    def test_scene_matching(self):
        scenes = [scene(cloud="20%"), scene("20240503", 0), scene("20240504", 21),
                  scene(cloud=""), scene("20240506", 99)]
        days = [daily(q=400), daily("20240503", q=600), daily("20240504", q=601)]
        result = hub.match_scenes(scenes, days)
        self.assertEqual([r["筛选"] for r in result], ["入选", "入选", "剔除", "剔除", "剔除"])
        self.assertIn("流量超出", result[2]["理由"])
        self.assertIn("云量缺失", result[3]["理由"])
        self.assertIn("同日流量缺测", result[-1]["理由"])
        self.assertIn("云量超限", result[-1]["理由"])

    def test_multiple_stations_require_selection(self):
        days = [daily(), daily(q=0, station="孙口")]
        with self.assertRaises(ValueError):
            hub.match_scenes([scene()], days)
        self.assertEqual(hub.match_scenes([scene()], days, station="孙口")[0]["流量(m³/s)"], 0)
        with self.assertRaises(ValueError):
            hub.match_scenes([scene()], days, qmin=700, qmax=600)


class CatalogTests(unittest.TestCase):
    @patch("hub._fetch")
    def test_beijing_day_boundaries(self, fetch):
        fetch.return_value = {"features": [
            {"id": "a", "properties": {"datetime": "2024-04-30T16:00:00Z", "eo:cloud_cover": 0}},
            {"id": "b", "properties": {"datetime": "2024-05-01T15:59:59Z", "eo:cloud_cover": -1}},
            {"id": "c", "properties": {"datetime": "2024-05-01T16:00:00Z"}},
        ]}
        for sensor in ("sentinel", "landsat"):
            result = hub.search_scenes("2024-05-01", "2024-05-01", sensor=sensor)
            self.assertEqual(fetch.call_args[0][1]["datetime"],
                             "2024-04-30T16:00:00Z/2024-05-01T15:59:59.999999Z")
            self.assertEqual([x["影像ID"] for x in result], ["b", "a"])
            self.assertEqual(result[0]["云量(%)"], "")
            self.assertEqual(result[1]["过境时间(北京时间)"], "2024-05-01 00:00:00")
            self.assertEqual(result[1]["云量(%)"], 0)

    @patch("hub._fetch")
    def test_invalid_query(self, fetch):
        for kw in [{"bbox": "x"}, {"bbox": "100,90,101,89"}, {"limit": 101},
                   {"limit": 1.2}, {"sensor": "https://example.com"}]:
            with self.assertRaises(ValueError):
                hub.search_scenes("2024-05-01", "2024-05-02", **kw)
        with self.assertRaises(ValueError):
            hub.search_papers(" ")
        fetch.assert_not_called()

    @patch("hub._fetch")
    def test_papers(self, fetch):
        fetch.return_value = {"message": {"items": [
            {"DOI": "10.1/abc", "title": ["River <i>width</i>"], "author": [{"given":"T","family":"X"}],
             "published": {"date-parts": [[2015]]}, "is-referenced-by-count": 0}, {}]}}
        rows = hub.search_papers("Lower Yellow River")
        self.assertEqual(rows[0]["年份"], 2015)
        self.assertEqual(rows[0]["题名"], "River width")
        self.assertEqual(rows[0]["被引次数"], 0)
        self.assertEqual(rows[0]["作者"], "T X")
        self.assertEqual(rows[1]["被引次数"], "")

    @patch("hub.urllib.request.build_opener")
    def test_errors(self, opener):
        for exc in [TimeoutError(), HTTPError("https://example.invalid",429, "Limit",{},None)]:
            opener.return_value.open.side_effect = exc
            with self.assertRaisesRegex(ValueError, "Crossref"):
                hub.search_papers("河道")


if __name__ == "__main__":
    unittest.main()
