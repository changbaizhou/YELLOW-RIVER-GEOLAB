from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import geo
from rasterio.io import MemoryFile
from rasterio.transform import from_origin


def fixture(rows, crs="EPSG:32650", nodata=None, transform=None, dtype="uint8"):
    values = np.array(rows, dtype=dtype)
    if values.ndim == 2:
        values = values[None, :, :]
    n, h, w = values.shape
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", crs=crs, transform=transform or from_origin(300000, 3910000, 10, 10),
                      count=n, height=h, width=w, dtype=dtype, nodata=nodata) as ds:
            ds.write(values)
        return mem.read()


class RasterTests(unittest.TestCase):
    def test_common_valid_and_crossings(self):
        a = fixture([[1, 0, 1, 255], [0, 1, 0, 1], [1, 1, 0, 0]], nodata=255)
        b = fixture([[0, 1, 1, 1], [1, 0, 0, 255], [1, 0, 0, 255]], nodata=255)
        m, png, diff = geo.analyze(a,b,{})
        self.assertEqual(m["class_counts"], {"0":2,"1":3,"2":2,"3":2,"255":3})
        self.assertEqual(m["valid"],9)
        self.assertAlmostEqual(m["delta"],-0.0001)
        self.assertAlmostEqual(m["valid_area"],0.0009)
        self.assertEqual(m["widths"][0]["前期水长_m"],20)
        self.assertEqual(m["widths"][1]["水长差_m"],-10)
        self.assertIsNone(m["widths"][3]["前期水长_m"])
        self.assertEqual([Image.open(BytesIO(png)).getpixel((x,0)) for x in range(4)],
                         [(206,117,55,255),(48,103,173,255),(22,121,108,255),(0,0,0,0)])
        with MemoryFile(diff) as mem, mem.open() as ds:
            self.assertEqual(ds.read(1).tolist(),[[1,2,3,255],[2,1,0,255],[3,1,0,255]])
            self.assertEqual(ds.nodata,255)
            self.assertEqual(ds.crs.to_epsg(),32650)
            self.assertEqual(json.loads(ds.tags()["sha256"]),m["sha256"])
        json.dumps(m,allow_nan=False)

    def test_index_and_subwindow(self):
        g = [[0,6,5,3,1],[0,3,7,1,3]]
        ir = [[0,3,5,5,1],[0,6,1,4,4]]
        a,b = fixture([g,ir]),fixture([ir,g])
        opts = dict(mode="index",green=1,ir=2,threshold=.2,scale=.1,offset=-.1,window=[1,0,4,2])
        m,_,t = geo.analyze(a,b,opts)
        self.assertEqual(m["bounds"],[300010,3909980,300050,3910000])
        self.assertEqual(m["valid"],7)
        with MemoryFile(t) as mem,mem.open() as ds:
            self.assertEqual(ds.read(1).tolist(),[[1,0,2,255],[2,1,2,0]])
            self.assertEqual(ds.transform,from_origin(300010,3910000,10,10))

    def test_bad_input(self):
        a = fixture([[0,1]])
        for other in ("file.tif", b"<VRTDataset/>", b"II*\0not-a-raster",
                      fixture([[0,1]],crs=None), fixture([[0,1]],crs="EPSG:32649"),
                      fixture([[0,1]],nodata=0), fixture([[1,2]]), fixture([[3]]),
                      fixture([[255,255]],nodata=255),fixture([[0,1]],transform=from_origin(300001,3910000,10,10))):
            with self.assertRaises(ValueError):
                geo.analyze(a,other,{})
        for opts in [dict(window=[0,0,3,1]),dict(window=[-1,0,1,1]),dict(window=[0,0,1.1,1]),
                     dict(mode="index",ir=1),dict(mode="index",threshold=2),dict(mode="index"),
                     dict(mode="index",scale=float("nan")),dict(mode="other")]:
            with self.assertRaises(ValueError):
                geo.analyze(a,a,opts)

    def test_ellipsoid(self):
        for code in [4326,4490]:
            a=fixture([[1,1]],crs=f"EPSG:{code}",transform=from_origin(115,36,.01,.01))
            m,_,_=geo.analyze(a,a,{})
            self.assertAlmostEqual(m["widths"][0]["前期水长_m"],1109.59,delta=.1)
            self.assertAlmostEqual(m["common"],2.0009,delta=.002)
            self.assertEqual(m["delta"],0)

    def test_gaocun_public_reference(self):
        file=ROOT/"samples"/"gaocun.zip"
        if not file.exists():
            self.skipTest("未附高村—孙口测试栅格")
        with ZipFile(file) as z:
            a,b=[z.read(next(n for n in z.namelist() if n.endswith(f"_{year}_active_channel_cleaned.tif"))) for year in (2000,2025)]
        m,_,_=geo.analyze(a,b,dict(window=[675,2255,390,172]))
        self.assertAlmostEqual(m["before"],5.51497563)
        self.assertAlmostEqual(m["after"],6.18104133)
        self.assertAlmostEqual(m["delta"],.66606569)
        self.assertEqual(m["class_counts"]["3"],2230)


if __name__=="__main__":
    unittest.main()
