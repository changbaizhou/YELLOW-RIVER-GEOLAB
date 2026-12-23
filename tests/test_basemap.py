"""同景 RGB 底图的版本、坐标和颜色。"""
import base64
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import basemap
import hub
import water

BBOX = hub._extent(None)
L8 = "LC08_L2SP_123036_20240510_20240514_02_T1_SR"
L5 = "LT05_L2SP_123035_19880507_20200917_02_T1_SR"
S2 = "S2A_MSIL2A_20230507T030521_N0509_R075_T50SLE_20230507T103147"
LAND = ("EPSG:32650",[30,0,330345,0,-30,3923895],322,180)
SENT = ("EPSG:32650",[20,0,330340,0,-20,3923900],483,271)


def landsat(sid):
    names = ["red","green","blue"]
    bands = (4,3,2) if sid.startswith("LC") else (3,2,1)
    return dict(collection="landsat-c2-l2",id="_".join(hub.LANDSAT.fullmatch(sid).groups()),
                properties={"proj:epsg":32650,"proj:transform":LAND[1]},
                assets={k:dict(href=f"https://example.invalid/{sid}_B{n}.TIF") for k,n in zip(names,bands)})


def sentinel():
    key = S2.replace("_N0509","")
    asset = {"proj:shape":[10980,10980],"proj:transform":[10,0,300000,0,-10,4000020]}
    return dict(id=key,collection="sentinel-2-l2a",
                properties={"s2:product_uri":S2+".SAFE","s2:processing_baseline":"05.09","proj:epsg":32650},
                assets={k:dict(asset) for k in ("B04","B03","B02")})


def rgb(data):
    with Image.open(BytesIO(base64.b64decode(data["png"],validate=True))) as img:
        return np.asarray(img.convert("RGBA"))


class BasemapTests(unittest.TestCase):
    def setUp(self):
        basemap._read.cache_clear()
        self.addCleanup(basemap._read.cache_clear)

    @patch("hub._fetch")
    def test_invalid_request_never_uses_network(self,fetch):
        for change in (dict(sid="https://example.invalid"),dict(sid=L8+"/"),dict(bbox=None),
                       dict(bbox=[115,35,116,36]),dict(width=1025),dict(crs="EPSG:32649"),
                       dict(affine=[30,0,330375,0,-30,3923895]),dict(width=321),dict(height=2.5)):
            params=dict(sid=L8,bbox=BBOX,crs=LAND[0],affine=LAND[1],width=322,height=180)
            with self.subTest(change=change), self.assertRaises(ValueError):
                basemap.fetch(**dict(params,**change))
        fetch.assert_not_called()

    @patch("water._pc_window")
    @patch("hub._fetch")
    def test_landsat_sensor_order_and_cache(self,fetch,window):
        arr = np.full((3,180,322),11000,np.uint16)
        arr[:,0,0] = [14000,11000,9000]
        arr[0,0,1] = 0
        window.return_value=arr
        for sid in (L5,L5.replace("LT05","LE07"),L8,L8.replace("LC08","LC09")):
            fetch.return_value=landsat(sid)
            data=basemap.fetch(sid,BBOX,*LAND)
            self.assertEqual(data,basemap.fetch(sid,list(map(float,BBOX.split(","))),*LAND))
            self.assertEqual(window.call_args.args[2],["red","green","blue"])
            self.assertEqual(data["sid"],sid)
            a=rgb(data)
            self.assertEqual(a.shape,(180,322,4))
            self.assertTrue(a[0,0,0]>a[0,0,1]>a[0,0,2])
            self.assertEqual(a[0,1,3],0)
        self.assertEqual(window.call_count,4)

    @patch("water._pc_window")
    @patch("hub._fetch")
    def test_landsat_version_and_grid(self,fetch,window):
        for case in ("date","collection","grid","crs","key"):
            item=landsat(L8)
            if case=="date":item["assets"]["red"]["href"]=item["assets"]["red"]["href"].replace("20240514","20240515")
            if case=="collection":item["collection"]="incorrect"
            if case=="grid":item["properties"]["proj:transform"]=[30,0,330350,0,-30,3923895]
            if case=="crs":item["properties"]["proj:epsg"]=32649
            if case=="key":item["id"]="other"
            fetch.return_value=item
            with self.subTest(case=case), self.assertRaises(ValueError):
                basemap.fetch(L8,BBOX,*LAND)
        window.assert_not_called()

    @patch("water._pc_window")
    @patch("water._s2_metadata",return_value=(10000,[-1000]*3))
    @patch("hub._fetch")
    @patch("sentinel_cog._item",side_effect=hub.CatalogUnavailable("目录不可用"))
    def test_pc_version_and_averaging(self,primary,fetch,meta,window):
        for case in ("version","grid","baseline"):
            item=sentinel()
            if case=="grid":item["assets"]["B04"]["proj:transform"]=[10,0,300001,0,-10,4000020]
            if case=="baseline":item["properties"]["s2:processing_baseline"]="05.10"
            if case=="version":item["properties"]["s2:product_uri"]="other.SAFE"
            fetch.return_value=item
            with self.subTest(case=case), self.assertRaises(ValueError):
                basemap.fetch(S2,BBOX,*SENT)
        window.assert_not_called()
        meta.assert_not_called()
        fetch.return_value=sentinel()
        raw=np.full((3,542,966),2000,np.uint16)
        raw[0,0,0]=4000
        raw[0,0,3]=0
        window.return_value=raw
        data=basemap.fetch(S2,BBOX,*SENT)
        self.assertIn("Microsoft",data["provider"])
        self.assertEqual(window.call_args.args[2],["B04","B03","B02"])
        self.assertEqual(window.call_args.args[4:6],(966,542))
        self.assertEqual(meta.call_args.args[3],(("B04",10),("B03",10),("B02",10)))
        a=rgb(data)
        self.assertEqual(a.shape,(271,483,4))
        self.assertGreater(a[0,0,0],a[0,0,1])
        self.assertEqual(a[0,1,3],0)

    @patch("hub._fetch")
    @patch("water.build_opener")
    def test_pc_rgb_offsets_follow_safe_band_indices(self,opener,fetch):
        root="https://sentinel2l2a01.blob.core.windows.net/sentinel2-l2/50/S/LE/2023/05/07/"+S2+".SAFE/"
        meta=root+"MTD_MSIL2A.xml"
        assets={"product-metadata":{"href":meta}}
        xml=f"<root><PRODUCT_URI>{S2}.SAFE</PRODUCT_URI><PROCESSING_BASELINE>05.09</PROCESSING_BASELINE>"
        xml+="<BOA_QUANTIFICATION_VALUE>10000</BOA_QUANTIFICATION_VALUE>"
        for idx,band in enumerate(("B02","B03","B04"),1):
            path=f"GRANULE/L2A_T50SLE/IMG_DATA/R10m/T50SLE_20230507T030521_{band}_10m"
            assets[band]={"href":root+path+".tif"}
            xml+=f'<IMAGE_FILE>{path}</IMAGE_FILE><BOA_ADD_OFFSET band_id="{idx}">-{idx}</BOA_ADD_OFFSET>'
        fetch.return_value={"href":meta+"?temporary"}
        bands=(("B04",10),("B03",10),("B02",10))
        for case in ("ok","invalid"):
            opener.return_value.open.return_value=BytesIO((xml+"</root>").encode())
            if case=="ok":
                self.assertEqual(water._s2_metadata(S2,assets,"05.09",bands),(10000,[-3,-2,-1]))
            else:
                assets["B02"]["href"]=assets["B03"]["href"]
                with self.assertRaisesRegex(ValueError,"波段路径"):
                    water._s2_metadata(S2,assets,"05.09",bands)

    @patch("hub._fetch")
    @patch("sentinel_cog._item",side_effect=hub.CatalogUnavailable("主目录不可用。"))
    def test_no_matching_s2_in_backup(self,primary,fetch):
        error=ValueError("未找到影像")
        error.__cause__=HTTPError("",404,"",{},None)
        fetch.side_effect=error
        with self.assertRaisesRegex(ValueError,"主目录不可用。备用源未提供同版本"):
            basemap.fetch(S2,BBOX,*SENT)

    @patch("sentinel_cog._band")
    @patch("hub._fetch")
    def test_earth_search_rgb_and_bad_href(self,fetch,band):
        item=sentinel()
        item["id"]="S2A_T50SLE_20230507T031401_L2A"
        item["collection"]="sentinel-2-c1-l2a"
        root="https://e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com/sentinel-2-c1-l2a/50/S/LE/2023/5/"+item["id"]
        item["assets"]={k:dict(item["assets"][b],href=f"{root}/{b}.tif")
                        for k,b in zip(("red","green","blue"),("B04","B03","B02"))}
        fetch.return_value={"features":[item]}
        good=item["assets"]["blue"]["href"]
        item["assets"]["blue"]["href"]=good.replace("B02","B03")
        with self.assertRaises(ValueError):
            basemap.fetch(S2,BBOX,*SENT)
        band.assert_not_called()
        item["assets"]["blue"]["href"]=good
        band.return_value=np.full((271,483),.1),np.ones((271,483),bool)
        data=basemap.fetch(S2,BBOX,*SENT)
        self.assertIn("Earth Search",data["provider"])
        self.assertEqual(band.call_count,3)
        self.assertEqual(rgb(data).shape,(271,483,4))
