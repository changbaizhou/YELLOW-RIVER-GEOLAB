import csv
import math
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import geo
import transects
import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin


def tif(data, geographic=False):
    a = np.array(data, dtype=np.uint8)
    t = from_origin(0, .0005, .001, .001) if geographic else from_origin(300000, 3910000, 10, 10)
    with MemoryFile() as buf:
        with buf.open(driver="GTiff", width=a.shape[1], height=a.shape[0], count=1,
                      crs="EPSG:4326" if geographic else "EPSG:32650",
                      transform=t, dtype="uint8", nodata=255) as ds:
            ds.write(a, 1)
        return buf.read()


def line(x, y, x1, y1, key="A"):
    return {"断面编号":key, "起点X":x, "起点Y":y, "终点X":x1, "终点Y":y1}


class TransectTest(unittest.TestCase):
    def test_multiple_braids_reverse(self):
        grid = tif([[0, 1, 1, 0, 3, 2, 0]])
        a, b = transects.measure(grid, [line(300000,3909995,300070,3909995),
                                      line(300070,3909995,300000,3909995,"B")], {})["rows"]
        for row in a,b:
            for key, expected in {"前期交长_m":30,"后期交长_m":20,"交长变化_m":-10,
                                  "前期连续段数":2,"后期连续段数":1,"质量标记":"完整覆盖"}.items():
                self.assertEqual(row[key], expected)

    def test_corner_and_partial(self):
        grid = tif([[1,0,0], [0,3,0], [0,0,2]])
        row = transects.measure(grid,[line(300005,3909995,300030,3909970)],{})["rows"][0]
        self.assertAlmostEqual(row["前期交长_m"], 15*math.sqrt(2), places=3)
        self.assertAlmostEqual(row["后期交长_m"], 20*math.sqrt(2), places=3)
        self.assertEqual(row["前期连续段数"], 1)
        self.assertIn("触及测线端点", row["质量标记"])

    def test_missing_and_outside(self):
        grid = tif([[1,255,1]])
        a, b, c = transects.measure(grid, [line(299990,3909995,300030,3909995),
                                          line(300010,3909995,300020,3909995,"B"),
                                          line(290000,3909995,290020,3909995,"C")], {})["rows"]
        self.assertEqual(a["有效覆盖率_pct"],50)
        self.assertEqual(a["前期连续段数"],2)
        self.assertEqual(a["后期交长_m"],0)
        for flag in ("部分越界","含缺测","水体被截断"):
            self.assertIn(flag, a["质量标记"])
        for row in (b,c):
            self.assertEqual(row["有效覆盖率_pct"],0)
            self.assertIsNone(row["前期交长_m"])
            self.assertIsNone(row["交长变化_m"])
        self.assertIn("图外",c["质量标记"])

    def test_geographic(self):
        grid = tif([[0,3,0]],True)
        row = transects.measure(grid,[line(0,0,.003,0)],{"crs":"EPSG:4326"})["rows"][0]
        self.assertAlmostEqual(row["前期交长_m"],6378137*math.radians(.001),places=3)
        self.assertEqual(row["交长变化_m"],0)

    def test_invalid(self):
        grid = tif([[3]],True)
        p = line(0,0,.001,0)
        for raster, rows, opts in ((grid,[],{}), (grid,[p,p],{}), (grid,[{}],{}),
                (grid,[line(0,0,.51,0)],{}),(grid,[line(0,0,0,0)],{}),
                (grid,[line(0,0,"nan",0)],{}), (grid,[p],{"crs":32650}),
                (tif([[4]]),[p],{}), (b"abc",[p],{})):
            with self.assertRaises(ValueError):
                transects.measure(raster,rows,opts)

    def test_gaocun(self):
        with ZipFile(HERE/"samples"/"gaocun.zip") as z:
            a,b = (z.read(z.namelist()[i]) for i in (0,-1))
        _,_,diff = geo.analyze(a,b,{"window":[675,2255,390,172]})
        with (HERE/"samples"/"lines.csv").open(encoding="utf-8-sig",newline="") as f:
            result = transects.measure(diff,list(csv.DictReader(f)),{"crs":4326})
        rows = result["rows"]
        self.assertEqual(len(rows),5)
        self.assertTrue(all(r["质量标记"]=="完整覆盖" for r in rows))
        self.assertEqual(rows[2]["前期连续段数"],3)
        self.assertEqual(rows[2]["后期连续段数"],1)
        self.assertAlmostEqual(rows[2]["交长变化_m"],-335.091)


if __name__=="__main__":
    unittest.main()
