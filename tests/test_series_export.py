import base64
import csv
import io
import json
from pathlib import Path
import sys
import unittest
import zipfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import geo
import series_export
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import transform


def frame(year, value=1):
    sid = f"LC08_L2SP_123036_{year}0510_{year}0514_02_T1_SR"
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", height=10, width=20, count=1, dtype="uint8", nodata=255,
                      transform=from_origin(330000,3920000,30,30), crs="EPSG:32650") as ds:
            ds.write(np.full((10,20),value,dtype=np.uint8),1)
            ds.update_tags(product_id=sid)
        tif = base64.b64encode(mem.read()).decode()
    axis = dict(center=[[330030,3919850],[330570,3919850]], length=540, sections=[
        dict(chainage=100, width=None, flag="岸线缺测", points=[]),
        dict(chainage=270, width=120, flag="完整覆盖", points=[[330300,3919790],[330300,3919910]])])
    return dict(year=year,date=f"{year}-05-10",sid=sid,crs="EPSG:32650",tif=tif,axis=axis)


def fixed(year, length):
    return {"年份":year, "基年":2023, "断面编号":"F001", "沿程_m":270,
            "起点X":330300, "起点Y":3919700, "终点X":330300, "终点Y":3920000,
            "水面总交长_m":length, "较基年变化_m":0 if length is not None else None,
            "质量标记":"未检出水体" if length is not None else "含缺测", "全期可比":"否"}


class ExportTests(unittest.TestCase):
    def test_arcgis_layers_and_csv(self):
        a,b = frame(2023),frame(2024)
        b["axis"] = None
        result = dict(frames=[a,b], fixed=[fixed(2023,0),fixed(2024,None)],
                      rows=[{"年份":2023,"数值":-0.5},{"年份":2024,"新列":"  =A1"}],
                      attempts=[{"影像ID":"=formula", "@危险":"\t+test"}],
                      stats=[{"年份":2023,"水文来源":"含模拟数据"}],
                      meta={"parameters":{"threshold":0.2,"bbox":"115,35,116,36"}})
        with zipfile.ZipFile(io.BytesIO(series_export.pack(result))) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()), {"masks/water_2023.tif","masks/water_2024.tif",
                 "annual.csv","fixed.csv","widths.csv","stats.csv","candidates.csv","attempts.csv",
                 "centerlines.geojson","normals.geojson","fixed.geojson","parameters.json"})
            self.assertEqual(z.read("masks/water_2023.tif"),base64.b64decode(a["tif"]))
            info = json.loads(z.read("parameters.json"))
            self.assertEqual(info["parameters"]["threshold"],0.2)
            self.assertTrue(info["demo"])
            def features(name):
                fc = json.loads(z.read(name+".geojson"))
                self.assertEqual(fc["type"],"FeatureCollection")
                for f in fc["features"]:
                    self.assertTrue(all(k.isascii() for k in f["properties"]))
                    self.assertEqual(f["geometry"]["type"], "LineString")
                    self.assertEqual(f["properties"]["demo"],1)
                return fc["features"]
            center, = features("centerlines")
            self.assertEqual(center["properties"]["sid"],a["sid"])
            xy = center["geometry"]["coordinates"]
            x,y = transform(4326,32650,*zip(*xy))
            np.testing.assert_allclose(np.column_stack([x,y]),a["axis"]["center"],rtol=0,atol=.01)
            normal, = features("normals")
            self.assertEqual(normal["properties"]["width_m"],120)
            self.assertEqual(normal["properties"]["chain_m"],270)
            rows = features("fixed")
            self.assertEqual([r["properties"]["water_m"] for r in rows],[0,None])
            self.assertEqual([r["properties"]["year"] for r in rows],[2023,2024])
            self.assertEqual(rows[0]["geometry"],rows[1]["geometry"])
            text = z.read("annual.csv")
            self.assertTrue(text.startswith(b"\xef\xbb\xbf"))
            entries = list(csv.DictReader(io.StringIO(text.decode('utf-8-sig'))))
            self.assertEqual(entries[0]["数值"], "-0.5")
            self.assertTrue(entries[1]["新列"].startswith("'"))
            self.assertIn("模拟",text.decode("utf-8"))
            dangerous = z.read("attempts.csv").decode("utf-8-sig")
            self.assertIn("'=formula",dangerous)
            self.assertIn("'@危险",dangerous)
            self.assertIn("'\t+test",dangerous)

    def test_accuracy_for_validated_years_only(self):
        a,b,c=frame(2022),frame(2023),frame(2024)
        for f in (a,c):
            f["validation"]=dict(evidence="独立判读",file={"name":"labels.csv"},rows=[
                {"日期":f["date"],"影像ID":f["sid"],"水体IoU_pct":91.2,"水体IoU_下限95_pct":87.6}])
        with zipfile.ZipFile(io.BytesIO(series_export.pack(dict(frames=[a,b,c])))) as z:
            self.assertIsNone(z.testzip())
            rows=list(csv.DictReader(io.StringIO(z.read("accuracy.csv").decode("utf-8-sig"))))
            self.assertEqual([r["日期"] for r in rows],[a["date"],c["date"]])
            self.assertEqual(rows[0]["水体IoU_下限95_pct"],"87.6")
            meta=json.loads(z.read("parameters.json"))
            self.assertNotIn("validation",meta["masks"][1])
            self.assertEqual(meta["masks"][2]["validation"]["evidence"],"独立判读")
        for records in ([{"日期":a["date"],"影像ID":b["sid"]}],[{},{}],[]):
            a["validation"]["rows"]=records
            with self.assertRaises(ValueError):
                series_export.pack(dict(frames=[a]))

    def test_no_frames_keeps_diagnostics(self):
        with zipfile.ZipFile(io.BytesIO(series_export.pack(dict(frames=[],stats=[{"年份":2022,"状态":"无影像"}])))) as z:
            self.assertIn('无影像', z.read('stats.csv').decode('utf-8-sig'))
            self.assertEqual(json.loads(z.read('centerlines.geojson'))['features'],[])
            self.assertIn('年份',z.read('annual.csv').decode('utf-8-sig'))

    def test_reject_bad_frames(self):
        good = frame(2024)
        for bad in [dict(year="../bad"),dict(year=2023),dict(date="2024-02-31"),
                    dict(crs="EPSG:4326"),dict(crs="EPSG:32661"),dict(crs="EPSG:32649"),
                    dict(tif="not-base64"),dict(tif="bm90LWFuLWltYWdl"),
                    dict(sid="../../water"),dict(tif=frame(2023)["tif"]),
                    dict(tif=frame(2024,value=2)["tif"]),
                    dict(axis=dict(center=[[float("nan"),0],[0,1]],sections=[],length=1))]:
            with self.subTest(keys=bad.keys()), self.assertRaises(ValueError):
                series_export.pack({"frames":[dict(good,**bad)]})
        with self.assertRaises(ValueError):
            series_export.pack({"frames":[good,good]})
        with self.assertRaises(ValueError):
            series_export.pack({"frames":[good],"fixed":[fixed(2023,0)]})
