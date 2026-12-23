from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import sys
import unittest
from unittest.mock import patch
import zipfile
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
import hub
import river_series
import water
from rasterio.io import MemoryFile


def options(**kw):
    return dict(dict(start="2022",end="2024",sensor="landsat",month="5",cloud=20,tries=3,
                     coverage=90,threshold=0,spacing=300,bbox=hub._extent(None)),**kw)


def directory(q):
    year = int(q["start"][:4])
    if year == 2023:
        return [],{}
    rows = [{"日期":f"{year}-05-{day}", "平台":"LANDSAT_8", "云量(%)":n,
             "影像ID":f"LC08_L2SP_123036_{year}05{day}_{year}0603_02_T1_SR"}
            for n,day in enumerate((10,26),1)]
    return rows,{"mode":"live","provider":"USGS","fetched":"2025-01-01"}


def extract(sid,bbox,threshold):
    t,w,h = water.grid(bbox,32650,water.Affine(30,0,196185,0,-30,3950115))
    mask = np.zeros((h,w),np.uint8)
    mask[75:85,:] = 1
    if "202405" in sid:
        mask[85:89,:] = 1
    if "0510_" in sid:
        mask[:70,:] = 255
    with MemoryFile() as mem:
        with mem.open(driver="GTiff",width=w,height=h,count=1,transform=t,crs="EPSG:32650",
                      dtype="uint8",nodata=255,compress="DEFLATE") as ds:
            ds.write(mask,1)
            ds.update_tags(product_id=sid)
        tif = mem.read()
    st = dict(provider="mock",width=w,height=h,pixel=30,transform=list(t)[:6],crs="EPSG:32650",
              total=w*h,valid=int((mask!=255).sum()),area=float((mask==1).sum())*.0009)
    return st,b"PNG",tif


class SeriesTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path=Path(tmp.name)/"lab.sqlite"
        app.init(path)
        self.db=app.database(path)
        self.addCleanup(self.db.close)

    def analyze(self,opts,stopped=lambda:False,search=directory,pid=1):
        return river_series.run(self.db,pid,opts,search,None,app.now,lambda *args:None,stopped)

    @patch("water.extract",side_effect=extract)
    def test_fallback_common_width_cache_and_export(self,fetch):
        res=self.analyze(options())
        self.assertEqual([r["年份"] for r in res["rows"]],[2022,2024])
        self.assertEqual([s["状态"] for s in res["stats"]],["已采用","无影像","已采用"])
        self.assertEqual([s["年内排序"] for s in res["attempts"]],[1,2,1,2])
        self.assertEqual([r["固定线总交长中位数_m"] for r in res["rows"]],[300,420])
        self.assertEqual([r["逐线变化中位数_m"] for r in res["rows"]],[0,120])
        self.assertGreater(res["rows"][1]["与基年配对线数"],0)
        self.assertEqual([r["连续水宽中位数_m"] for r in res["rows"]],[300,420])
        self.assertEqual(res["rows"][0]["共同有效率_pct"],100)
        self.assertTrue(all(0 < r["共同区水面保留率_pct"] <= 100 for r in res["rows"]))
        for r in res["rows"]:
            self.assertAlmostEqual(r["共同区水面保留率_pct"],100*r["共同区水面_km2"]/r["单景水面_km2"],places=3)
        self.assertEqual(len(res["frames"]),2)
        self.assertEqual(fetch.call_count,4)
        cached=self.analyze(options(spacing=600))
        self.assertEqual(fetch.call_count,4)
        self.assertLess(len(cached["widths"]),len(res["widths"]))
        self.assertTrue(all(r["掩膜来源"]=="本机掩膜" for r in cached["attempts"]))
        self.analyze(options(threshold=.2))
        self.analyze(options(),pid=2)
        self.assertEqual(fetch.call_count,12)
        import series_export
        with zipfile.ZipFile(io.BytesIO(series_export.pack(res))) as z:
            self.assertEqual(len(json.loads(z.read("centerlines.geojson"))["features"]),2)
            self.assertEqual(len(json.loads(z.read("fixed.geojson"))["features"]),len(res["fixed"]))
            self.assertNotIn("masks/water_2023.tif",z.namelist())

    @patch("water.extract")
    def test_pick_only_and_cancel(self,fetch):
        pick=self.analyze(options(only=True))
        self.assertEqual(len(pick["candidates"]),4)
        self.assertEqual(pick["rows"],[])
        cancelled=self.analyze(options(),lambda:True)
        self.assertTrue(cancelled["stopped"])
        self.assertEqual(cancelled["stats"],[])
        fetch.assert_not_called()

    @patch("water.extract",side_effect=extract)
    def test_stop_after_one_year(self,fetch):
        result=self.analyze(options(),lambda:fetch.call_count>=2)
        self.assertTrue(result["stopped"])
        self.assertEqual(len(result["rows"]),1)
        self.assertEqual(result["stats"][-1]["状态"],"未处理")

    @patch("app.scene_search",side_effect=lambda db,pid,q,offline:directory(q))
    @patch("water.extract",side_effect=ValueError("同版产品缺失"))
    def test_no_match_and_cleanup(self,fetch,search):
        result=app.process(self.db,dict(op="series",job="test",opts=options(tries=1)),{})
        self.assertEqual(len(result["attempts"]),2)
        self.assertEqual(result["frames"],[])
        self.assertTrue(all(x["处理结果"]=="同版产品缺失" for x in result["attempts"]))
        self.assertEqual(app.series_jobs,{})
        with self.assertRaises(ValueError):
            app.process(self.db,dict(op="series",job="bad",opts=options(coverage=103)),{})
        self.assertEqual(app.series_jobs,{})

    def test_parameters_before_network(self):
        for kw in ({"threshold":"nan"},{"spacing":20},{"tries":0},{"start":1970},{"month":0},{"end":2021}):
            with self.assertRaises(ValueError):
                self.analyze(options(**kw),search=lambda q:self.fail("网络请求早于参数检查"))
