import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hub
import scene_picker

OPTS = dict(sensor="landsat", start="2024", end="2024", month="5",
            bbox="115.132,35.397,115.237,35.444", cloud="20", qmin="400", qmax="600", station="")
INFO = dict(mode="live", provider="USGS LandsatLook", fetched="2026-11-01T13:04:00+08:00")


def scene(day, cloud, path="123036"):
    return {"日期": day, "影像ID": f"LC08_L2SP_{path}_{day.replace('-', '')}_20240610_02_T1_SR",
            "云量(%)": cloud, "平台": "LANDSAT_8", "过境时间(北京时间)": day + " 11:00:00", "来源": "USGS"}


def flow(day, q, station="高村", source=""):
    return {"日期": day, "流量(m³/s)": q, "站名": station, "来源": source}


class PickerTests(unittest.TestCase):
    def test_calendar_and_rank(self):
        raw = [scene("2024-02-29", 0), scene("2024-02-14", 1),
               scene("2024-02-16", 1), scene("2024-02-15", 1),
               scene("2024-02-14", 1, "123035")]
        search = Mock(side_effect=[([],INFO), (raw, INFO)])
        result = scene_picker.select(dict(OPTS, start="2023", month="02"), search)
        self.assertEqual([call.args[0]["end"] for call in search.call_args_list], ["2023-02-28","2024-02-29"])
        self.assertEqual(search.call_args.args[0], dict(sensor="landsat", start="2024-02-01",
                         end="2024-02-29", bbox=OPTS["bbox"], limit=100))
        rows = result["rows"]
        self.assertEqual([r["影像ID"] for r in rows], [raw[i]["影像ID"] for i in (0,3,4,1,2)])
        self.assertEqual([r["年内排序"] for r in rows], [1,2,3,4,5])
        self.assertEqual([r["状态"] for r in result["stats"]], ["无影像","已选景"])
        self.assertEqual(rows[0]["水文来源"], "未配流")
        self.assertFalse(result["demo"])
        self.assertNotIn("年份",raw[0])

    def test_rejected_cloud_ids_dates(self):
        raw = [scene("2024-05-26", 20), scene("2024-05-26", 20),
               scene("2024-05-20", ""), scene("2024-05-01", 20.001),
               scene("2024-04-30", 0), {"影像ID":"错误编号", "日期":"2024-05-12", "云量(%)":0}]
        result = scene_picker.select(OPTS, lambda q:(raw, INFO))
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["rows"][0]["云量(%)"], 20)
        stat = result["stats"][0]
        self.assertEqual((stat["目录景数"],stat["合格景数"]), (6,1))
        self.assertIn("云量缺失", stat["说明"])
        self.assertIn("云量超限", stat["说明"])
        self.assertIn("重复",stat["说明"])

    def test_sentinel_and_cache(self):
        sid = "S2A_MSIL2A_20240531T030531_N0510_R075_T50SLE_20240531T085652"
        raw = [{"影像ID": sid, "日期":"2024-05-31", "云量(%)":"20%"}]
        info = dict(INFO, mode="cache", provider="Copernicus OData", reason="连接中断。")
        result = scene_picker.select(dict(OPTS, sensor="sentinel"), lambda q:(raw,info))
        first = result["rows"][0]
        self.assertEqual(first["影像ID"], sid)
        self.assertEqual(first["目录"],"Copernicus OData")
        self.assertEqual(first["获取时间"],INFO["fetched"])
        self.assertEqual(first["清单状态"],"本机缓存")
        self.assertIn("连接中断",result["stats"][0]["说明"])

    def test_failed_years_and_capped(self):
        raw = [scene("2024-05-01", 21, str(123000+i)) for i in range(100)]
        search = Mock(side_effect=[hub.CatalogUnavailable("超时"), (raw, dict(INFO,mode="backup"))])
        result = scene_picker.select(dict(OPTS,start="2023"), search)
        failed, empty = result["stats"]
        self.assertFalse(result["rows"])
        self.assertEqual(failed["状态"],"检索失败")
        self.assertIn("超时",failed["说明"])
        self.assertEqual(empty["状态"],"无合格景")
        self.assertEqual(empty["目录景数"],100)
        self.assertEqual(empty["合格景数"],0)
        self.assertIn("100",empty["说明"])
        self.assertEqual(empty["清单状态"],"备用目录")
        self.assertEqual(set(failed),set(empty))

    def test_flow_matching(self):
        days = [flow("2024-05-01", 600),flow("2024-05-02", 601),flow("2024-05-03",400,source="模拟"),
                flow("2024-05-04",550,"孙口")]
        search = Mock(return_value=([scene(f"2024-05-0{i}",5-i) for i in range(1,5)],INFO))
        result = scene_picker.select(dict(OPTS,station="高村"), search, days)
        self.assertEqual([r["流量(m³/s)"] for r in result["rows"]], [400,600])
        self.assertTrue(result["demo"])
        for row in result["rows"]:
            self.assertEqual(row["站名"],"高村")
            self.assertIn("模拟",row["水文来源"])
            self.assertEqual(row["筛选"],"入选")
        self.assertIn("流量缺测",result["stats"][0]["说明"])
        self.assertIn("流量超出",result["stats"][0]["说明"])

    def test_flow_required_in_selected_month_before_search(self):
        search = Mock(return_value=([],INFO))
        for days in ([{"日期":"2024-05-01","站名":"高村","输沙率(t/s)":1}],
                     [flow("2024-05-01","","高村"),flow("2024-05-01",500,"孙口")],
                     [flow("2023-05-01",500),flow("2024-06-01",500)]):
            with self.subTest(days=days), self.assertRaisesRegex(ValueError,"日流量"):
                scene_picker.select(dict(OPTS,station="高村"),search,days)
        search.assert_not_called()
        scene_picker.select(dict(OPTS,qmin=0),search,[flow("2024-05-01",0)])
        search.assert_called_once()

    def test_validate_before_search(self):
        search = Mock()
        for changes in (dict(sensor="x"),dict(month=0),dict(month=13),dict(month=2.3),
                        dict(start=2014,sensor="sentinel"),dict(start="1981"),
                        dict(start=2025,end=2024),dict(end=dt.datetime.now(hub.CN).year+1),
                        dict(start=1982,end=2042),dict(bbox="100,32,80,30"),dict(bbox=""),
                        dict(cloud=-1),dict(cloud=101),dict(cloud="nan"),dict(cloud="")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                scene_picker.select(dict(OPTS,**changes), search)
        day = flow("2024-05-02",500)
        for changes, days in [(dict(qmin=610), [day]), (dict(qmin=""), [day]),
                              (dict(station="孙口"), [day]), ({}, [day,day]), ({}, []),
                              ({}, [day,flow("2024-05-01",500,"孙口")])]:
            with self.subTest(changes=changes, daily=days), self.assertRaises(ValueError):
                scene_picker.select(dict(OPTS,**changes), search, days)
        search.assert_not_called()
