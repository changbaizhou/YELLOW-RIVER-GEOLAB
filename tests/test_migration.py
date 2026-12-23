"""多年河宽到迁移分析的本地传递、网格校验和成果复算。"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import base64
import csv
import io
from types import SimpleNamespace
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
from test_river_series import options,directory,extract


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name)/"lab.sqlite"
        self.enterContext(patch.object(app,"HOME",path.parent,create=True))
        app.init(path)
        self.db = app.database(path)
        self.addCleanup(self.db.close)
        with patch("app.scene_search",side_effect=lambda db,pid,q,offline:directory(q)), patch("water.extract",side_effect=extract):
            self.series = app.process(self.db,dict(op="series",opts=options()),{})
        self.opts = dict(start="2022",end="2024",downstream="east",source="current")

    def run_pair(self,**updates):
        return app.process(self.db,dict(op="migration",opts=dict(self.opts,**updates),series=self.series),{})

    def test_pair_archive_and_export(self):
        result = self.run_pair()
        row = result["summary"][0]
        self.assertGreater(row["主统计线数"],0)
        self.assertEqual(row["左岸位移中位数_m"],0)
        self.assertEqual(row["右岸位移中位数_m"],-120)
        self.assertAlmostEqual(row["前期弯曲度"],1)
        self.assertGreater(result["area"]["gain"],0)
        self.assertEqual(result["area"]["loss"],0)
        self.assertFalse(result["demo"])
        self.assertIn("未配流",result["notes"][0])
        saved = app.process(self.db,dict(op="save",result=self.series,name="test"),{})["history"][0]["id"]
        ref = app.process(self.db,dict(op="migration_source",id=saved),{})
        self.assertEqual(len(ref["dates"]),2)
        r = app.process(self.db,dict(op="migration",opts=dict(self.opts,source=str(saved))),{})
        self.assertEqual(result["rows"],r["rows"])
        out = app.process(self.db,dict(op="migration_zip",result=r),{})
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(out["zip"]))) as z:
            self.assertIsNone(z.testzip())
            self.assertIn("water_change.tif",z.namelist())
        other = app.process(self.db,dict(op="new",name="another"),{})["pid"]
        with self.assertRaises(ValueError):
            app.process(self.db,dict(op="migration_source",id=saved,pid=other),{})

    def test_two_comparisons_use_the_same_baseline(self):
        def all_years(q):
            if q["start"].startswith("2023"):
                rows,info=directory({"start":"2022-05-01"})
                for row in rows:
                    for key in ("日期","影像ID"):
                        row[key]=row[key].replace("2022","2023")
                return rows,info
            return directory(q)
        with patch("app.scene_search",side_effect=lambda db,pid,q,offline:all_years(q)), patch("water.extract",side_effect=extract):
            self.series=app.process(self.db,dict(op="series",opts=options()),{})
        result=self.run_pair()
        self.assertEqual([r["年份"] for r in result["trend"]],[2023,2024])
        self.assertEqual([r["右岸位移中位数_m"] for r in result["trend"]],[0,-120])
        self.assertEqual(len(result["track"]),2*len(result["rows"]))
        self.assertTrue(all(r["前期日期"].startswith("2022") for r in result["track"]))
        self.assertFalse(self.run_pair(start=2023)["trend"])

    def test_reject_missing_years_direction_and_changed_masks(self):
        for opts in (dict(start=2024),dict(start=2023),dict(downstream=""),dict(end=2021)):
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                self.run_pair(**opts)
        f = self.series["frames"][-1]
        f["affine"][2] += 30
        with self.assertRaisesRegex(ValueError,"网格"):
            self.run_pair()
        f["affine"][2] -= 30
        self.series["rows"][-1]["掩膜SHA256"]="altered"
        with self.assertRaisesRegex(ValueError,"校验"):
            self.run_pair()

    def test_measurement_unavailable_and_demo(self):
        self.series["demo"]=True
        r=self.run_pair(downstream="north")
        self.assertTrue(r["demo"])
        self.assertEqual(r["summary"][0]["主统计线数"],0)
        self.assertIsNone(r["summary"][0]["中心线位移中位数_m"])
        self.series["fixed"]=[]
        with self.assertRaisesRegex(ValueError,"固定测线"):
            self.run_pair()

    def test_single_scene_validation_and_base_grid(self):
        f=self.series["frames"][0]
        masks=[{k:f[k] for k in ("year","date","sid","crs","tif")}]
        pts=app.process(self.db,dict(op="water_samples",masks=masks),{})["samples"]
        self.assertEqual(pts,[p for p in self.run_pair()["samples"] if p["日期"]==f["date"]])
        self.assertTrue(all(not p["参考类别"] and "判定类别" not in p for p in pts))
        stream=io.StringIO()
        writer=csv.DictWriter(stream,fieldnames=list(pts[0]))
        writer.writeheader()
        writer.writerows(dict(p,参考类别=i%2) for i,p in enumerate(pts))
        upload=SimpleNamespace(filename="blind.csv",file=io.BytesIO(stream.getvalue().encode()))
        v=app.process(self.db,dict(op="migration_score",masks=masks,evidence="test"),{"ref":upload})["validation"]
        self.assertEqual(v["rows"][0]["样点数"],len(pts))
        self.assertEqual(v["file"]["name"],"blind.csv")
        self.assertIsNotNone(v["rows"][0]["水体IoU_下限95_pct"])
        with patch("basemap.fetch",return_value={"png":"rgb"}) as fetch:
            data={k:f[k] for k in ("sid","crs","affine","width","height")}
            bbox=self.series["meta"]["parameters"]["bbox"]
            self.assertEqual(app.process(self.db,dict(op="basemap",bbox=bbox,**data),{}),{"png":"rgb"})
            fetch.assert_called_once_with(f["sid"],bbox,f["crs"],f["affine"],f["width"],f["height"])

    def test_position_csv_from_measurements(self):
        r=self.run_pair()
        pair={k:r[k] for k in ("rows","first","last")}
        items=app.process(self.db,dict(op="position_template",**pair),{})["samples"]
        stream=io.StringIO()
        writer=csv.DictWriter(stream,fieldnames=list(items[0]))
        writer.writeheader()
        for item in items:
            line=next(row for row in r["rows"] if row["断面编号"]==item["断面编号"])
            period="前期" if item["日期"]==r["first"]["date"] else "后期"
            for side in ("左岸","右岸"):
                item[side+"参考距离_m"]=sum((line[period+side+k]-item["起点"+k])**2 for k in "XY")**.5+1
            writer.writerow(item)
        upload=SimpleNamespace(filename="banks.csv",file=io.BytesIO(stream.getvalue().encode()))
        v=app.process(self.db,dict(op="position_score",evidence="test",**pair),{"ref":upload})["validation"]
        self.assertEqual(len(v["summary"]),8)
        for row in v["summary"]:
            self.assertEqual(row["RMSE_m"],1 if "水边线" in row["指标"] else 0)

    def test_blind_upload_score_and_zip(self):
        r=self.run_pair()
        points=r["samples"]
        self.assertNotIn("判定类别",points[0])
        self.assertEqual(len(points),300)
        self.assertEqual(len({p["样点编号"] for p in points}),300)
        stream=io.StringIO()
        writer=csv.DictWriter(stream,fieldnames=list(points[0]))
        writer.writeheader()
        for p in points:
            writer.writerow(dict(p,参考类别=0) if p["日期"]==r["first"]["date"] else p)
        upload=SimpleNamespace(filename="reference.csv",file=io.BytesIO(stream.getvalue().encode()))
        ref=app.process(self.db,dict(op="migration_score",masks=r["masks"],evidence="test"),{"ref":upload})
        scores=ref["validation"]["rows"]
        self.assertEqual(len(scores),1)
        self.assertEqual(scores[0]["水体精确率_pct"],0)
        self.assertIsNone(scores[0]["水体召回率_pct"])
        out=app.process(self.db,dict(op="migration_zip",result=dict(r,**ref)),{})
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(out["zip"]))) as z:
            self.assertIn("accuracy.csv",z.namelist())
            self.assertNotIn("判定类别",z.read("validation_points.csv").decode("utf-8-sig"))
