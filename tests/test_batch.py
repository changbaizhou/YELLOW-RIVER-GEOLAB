import csv
import hashlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import batch
import numpy as np
from rasterio.io import MemoryFile
from rasterio.transform import from_origin


def package(files):
    out = io.BytesIO()
    with ZipFile(out,"w",compression=ZIP_DEFLATED) as z:
        for name,data in files.items():
            z.writestr(name,data)
    return out.getvalue()


def tif(values):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff",crs="EPSG:32650",transform=from_origin(310000,3940000,10,10),
                      width=len(values),height=1,count=1,dtype="uint8",nodata=255) as grid:
            grid.write(np.array([values],dtype="uint8"),1)
        return mem.read()


class BatchTest(unittest.TestCase):
    def test_pairwise(self):
        later = tif([255,0,1,1])
        files = {"1999/abc_2001_2021.TIFF":later,"2000.tif":tif([1,1,0,0]),
                 "2002.tif":tif([0,0,1,1]),"notes.txt":b"n"}
        res = batch.analyze(package(files),[],{})
        a,b,c = res["rows"]
        self.assertEqual([r["年份"] for r in res["rows"]],[2000,2001,2002])
        self.assertEqual(b["共同有效率_pct"],75)
        self.assertAlmostEqual(b["基年面积_km2"],.0001)
        self.assertAlmostEqual(b["净变化_km2"],.0001)
        self.assertAlmostEqual(c["基年面积_km2"],.0002)
        self.assertEqual(c["净变化_km2"],0)
        self.assertEqual(a["净变化_km2"],0)
        self.assertIn("小于", b["复核"])
        self.assertEqual(b["SHA256"],hashlib.sha256(later).hexdigest())
        self.assertEqual(res["lines"],[])

    def test_excluded(self):
        data = tif([0,1])
        files = {"1990.tif":data,"1991.tif":b"bad","x/19920301.tif":data,
                 "1993.tif":tif([1,1,0]),"1994.tif":tif([255,255]),"1995.tif":data}
        res = batch.analyze(package(files),[],{})
        self.assertEqual([r["年份"] for r in res["rows"]],[1990,1995])
        self.assertEqual([r["年份"] for r in res["excluded"]],[None,1991,1993,1994])
        self.assertEqual(res["excluded"][1]["SHA256"],hashlib.sha256(b"bad").hexdigest())

    def test_rejected(self):
        for data in [b"bad",package({"a.tif":b""}),package({"1994.tif":b"","b1994.tif":b""}),
                     package({"1994.tif":b"","1995.tif":b""}),
                     package({f"{y}.tif":b"" for y in range(1900,2001)})]:
            with self.assertRaises(ValueError):
                batch.analyze(data,[],{})
        buf = package({"1994.tif":bytes(1024),"1995.tif":bytes(1024)})
        with patch.object(batch,"_LIMIT",512), self.assertRaisesRegex(ValueError,"单景"):
            batch.analyze(buf,[],{})
        with patch.object(batch,"_TOTAL",1500), self.assertRaisesRegex(ValueError,"总展开"):
            batch.analyze(buf,[],{})
        with patch.object(batch,"_LIMIT",30), self.assertRaisesRegex(ValueError,"ZIP"):
            batch.analyze(buf,[],{})

    def test_gaocun(self):
        samples = HERE / "samples"
        with (samples/"lines.csv").open(encoding="utf-8-sig",newline="") as f:
            lines = list(csv.DictReader(f))
        res = batch.analyze((samples/"gaocun.zip").read_bytes(),lines,{"window":[675,2255,390,172]})
        self.assertEqual(len(res["rows"]),26)
        self.assertEqual(len(res["lines"]),130)
        self.assertEqual(res["excluded"],[])
        self.assertEqual(res["rows"][0]["年份"],2000)
        self.assertEqual(res["rows"][-1]["年份"],2025)
        self.assertAlmostEqual(res["rows"][-1]["净变化_km2"],.666065693)
        self.assertAlmostEqual(res["lines"][-3]["交长_m"],681.848)


if __name__=="__main__":
    unittest.main()
