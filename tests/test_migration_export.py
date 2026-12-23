import base64
import csv
import io
import json
from pathlib import Path
import sys
import unittest
import zipfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import migration_export
import water_validation
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import transform


def frame(year, values):
    t = from_origin(330000, 3920000, 30, 30)
    return dict(year=year, date=f"{year}-05-10", sid=f"LC08_L2SP_123036_{year}0510_{year}0514_02_T1_SR",
                crs="EPSG:32650", transform=t, pixel=30, mask=np.array(values, dtype=np.uint8))


def source(f, y):
    h,w = f["mask"].shape
    return dict(year=f["year"], date=f["date"], sid=f["sid"], crs=f["crs"], pixel=f["pixel"],
                affine=list(f["transform"])[:6], width=w, height=h, center=[[330000,y],[330150,y]])


class MigrationExportTests(unittest.TestCase):
    def setUp(self):
        self.a = frame(2022, [[0,1,0,1,255],[255,1,1,0,0],[0,0,1,0,1]])
        self.b = frame(2024, [[0,0,1,1,0],[255,255,1,255,0],[0,0,0,1,0]])
        self.row = {"断面编号":"F001","沿程_m":60,"起点X":330060,"起点Y":3919910,
                    "终点X":330060,"终点Y":3920000,"质量标记":"完整覆盖"}
        for period, y in (("前期",3919960),("后期",3919950)):
            for key, dy in (("中心",0),("左岸",30),("右岸",-30)):
                self.row[period+key+"X"] = 330060
                self.row[period+key+"Y"] = y+dy
                label = "中心线" if key=="中心" else key
                self.row[label+"位移_m"] = -10
                self.row[label+"速率_m年"] = -5

    def result(self):
        missing = dict(self.row, 断面编号="F002", 质量标记="缺测")
        for k in self.row:
            if k.startswith(("前期","后期")) or "位移" in k or "速率" in k:
                missing[k] = None
        return dict(migration_export.change(self.a,self.b),
                    first=source(self.a,3919960), last=source(self.b,3919950),
                    summary=[{"前期":2022,"后期":2024,"状态":"  =A1"}], rows=[self.row,missing],
                    meta={"op":"migration","parameters":{"downstream":"east"}},
                    notes=["两期共同有效范围"], demo=False)

    def test_change_grid_palette_and_area(self):
        r = self.result()
        for k, n in (("valid",11), ("loss",3), ("gain",2), ("stable",2)):
            self.assertAlmostEqual(r["area"][k], n*.0009)
        img = Image.open(io.BytesIO(base64.b64decode(r["png"])))
        self.assertEqual(img.size,(5,3))
        self.assertEqual([img.getpixel((x,0)) for x in range(5)], [
            (242,240,232),(217,119,52),(0,157,136),(39,100,139),(193,203,210)])
        with MemoryFile(base64.b64decode(r["tif"])) as mem, mem.open() as ds:
            self.assertEqual(ds.read(1).tolist(),[[0,1,2,3,255],[255,255,3,255,0],[0,0,1,2,1]])
            self.assertEqual(ds.crs.to_epsg(),32650)
            self.assertEqual(ds.transform,self.a["transform"])
            self.assertEqual(ds.nodata,255)
            self.assertIn(self.b["sid"],ds.tags().values())

    def test_export_signed_values_and_coordinates(self):
        r = self.result()
        r["trend"] = [{"年份":2024}]
        r["track"] = [{"水文来源":"含模拟数据","公式":"@test"}]
        with zipfile.ZipFile(io.BytesIO(migration_export.pack(r))) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()),{"water_change.tif","parameters.json","summary.csv",
                "migration.csv","centerlines.geojson","transects.geojson","positions.geojson","trend.csv","track.csv",
                "position_template.csv"})
            prompts=list(csv.DictReader(io.StringIO(z.read("position_template.csv").decode("utf-8-sig"))))
            self.assertEqual([p["日期"] for p in prompts],[self.a["date"],self.b["date"]])
            self.assertTrue(all(p["断面编号"]=="F001" and not p["左岸参考距离_m"] for p in prompts))
            self.assertNotIn("前期左岸X",prompts[0])
            self.assertEqual(z.read("water_change.tif"),base64.b64decode(r["tif"]))
            meta = json.loads(z.read("parameters.json"))
            self.assertEqual(meta["parameters"]["downstream"],"east")
            self.assertTrue(meta["demo"])
            self.assertIn("'  =A1",z.read("summary.csv").decode("utf-8-sig"))
            self.assertIn("'@test",z.read("track.csv").decode("utf-8-sig"))
            valid,missing = csv.DictReader(io.StringIO(z.read("migration.csv").decode("utf-8-sig")))
            self.assertEqual(valid["中心线位移_m"],"-10")
            self.assertIn("模拟",valid["模拟标识"])
            self.assertEqual(missing["中心线位移_m"],"")
            lines = json.loads(z.read("centerlines.geojson"))["features"]
            self.assertEqual([f["properties"]["sid"] for f in lines],[self.a["sid"],self.b["sid"]])
            valid,missing = json.loads(z.read("transects.geojson"))["features"]
            self.assertEqual(valid["geometry"]["type"],"LineString")
            self.assertEqual(valid["properties"]["center_m"],-10)
            self.assertEqual(valid["properties"]["left_m_y"],-5)
            self.assertIsNone(missing["properties"]["right_m"])
            pts = json.loads(z.read("positions.geojson"))["features"]
            self.assertEqual(len(pts),6)
            self.assertTrue(all(f["geometry"]["type"]=="Point" for f in pts))
            self.assertTrue(all(f["properties"]["line_id"]=="F001" for f in pts))
            coords = [p["geometry"]["coordinates"] for p in pts]
            x,y = transform(4326,32650,*zip(*coords))
            np.testing.assert_allclose(x,330060,rtol=0,atol=.01)
            np.testing.assert_allclose(sorted(y),[3919920,3919930,3919950,3919960,3919980,3919990],
                                       rtol=0,atol=.01)

    def test_validation_exports(self):
        r=self.result()
        refs=water_validation.position_template(r["rows"],r["first"],r["last"])
        for row in refs:
            row.update(左岸参考距离_m=75,右岸参考距离_m=15)
        score=water_validation.position_score(r["rows"],r["first"],r["last"],refs)
        r["positionValidation"]=dict(score,evidence="独立资料",file={"name":"reference.csv"})
        r["validation"]=dict(rows=[{"日期":self.a["date"],"影像ID":self.a["sid"],"水体IoU_pct":80}],
                             evidence="同期标签",file={"name":"labels.csv"})
        with zipfile.ZipFile(io.BytesIO(migration_export.pack(r))) as z:
            self.assertIsNone(z.testzip())
            meta=json.loads(z.read("parameters.json"))
            self.assertEqual(meta["positionValidation"]["evidence"],"独立资料")
            self.assertEqual(meta["validation"]["file"]["name"],"labels.csv")
            self.assertEqual(meta["validation"]["rows"],r["validation"]["rows"])
            self.assertEqual(meta["positionValidation"]["summary"],score["summary"])
            self.assertNotIn("details",meta["positionValidation"])
            read=lambda name:list(csv.DictReader(io.StringIO(z.read(name+".csv").decode("utf-8-sig"))))
            self.assertEqual(len(read("position_details")),8)
            self.assertEqual(len(read("position_accuracy")),8)
            self.assertEqual(float(read("position_accuracy")[-1]["Bias_m"]),-10)
            self.assertEqual(read("accuracy")[0]["水体IoU_pct"],"80")
            self.assertTrue(all(row["左岸参考距离_m"]=="" for row in read("position_template")))
        r["positionValidation"]["details"][0]["断面编号"]="F002"
        with self.assertRaises(ValueError):
            migration_export.pack(r)

    def test_invalid_masks(self):
        for change in (dict(crs="EPSG:32649"),dict(transform=from_origin(330001,3920000,30,30)),
                       dict(mask=np.zeros((1,2))),dict(mask=np.full((3,5),255)),
                       dict(mask=np.full((3,5),2))):
            with self.subTest(keys=change.keys()), self.assertRaises(ValueError):
                migration_export.change(self.a,dict(self.b,**change))

    def test_reject_inconsistent_export(self):
        r = self.result()
        for bad in (dict(first=dict(r["first"],sid="../a")), dict(last=dict(r["last"],affine=[0]*6)),
                    dict(last=dict(r["last"],crs="EPSG:32649")),dict(first=dict(r["first"],year=2020)),
                    dict(tif="not a tiff"),dict(tif=base64.b64encode(b"<VRTDataset/>").decode()),
                    dict(area=dict(r["area"],gain=123)), dict(rows=[dict(self.row,起点X=0)]),
                    dict(rows=[dict(self.row,前期中心X=float("nan"))]),
                    dict(track=[{}]*180001)):
            with self.subTest(keys=bad.keys()), self.assertRaises(ValueError):
                migration_export.pack(dict(r,**bad))

    def test_no_vectors_except_centerlines(self):
        r = dict(self.result(),rows=[])
        with zipfile.ZipFile(io.BytesIO(migration_export.pack(r))) as z:
            self.assertEqual(json.loads(z.read("positions.geojson"))["features"],[])
            self.assertEqual(json.loads(z.read("transects.geojson"))["features"],[])
            self.assertNotIn("track.csv",z.namelist())
            self.assertNotIn("position_template.csv",z.namelist())
            self.assertIn("断面编号",z.read("migration.csv").decode("utf-8-sig"))
