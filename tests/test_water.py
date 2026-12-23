from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hub
import geo
import water
from rasterio.io import MemoryFile

L8 = 'LC08_L2SP_123036_20240510_20240514_02_T1_SR'
KEY = 'LC08_L2SP_123036_20240510_02_T1'
T = water.Affine(30, 0, 196185, 0, -30, 3950115)
BBOX = hub._extent(None)
S2 = 'S2A_MSIL2A_20230524T025531_N0510_R032_T50SLE_20240907T002502'
PC_KEY = 'S2A_MSIL2A_20230524T025531_R032_T50SLE_20240907T002502'
ROOT = 'https://sentinel2l2a01.blob.core.windows.net/sentinel2-l2/50/S/LE/2023/05/24/'+S2+'.SAFE/'
MTD = ROOT+'MTD_MSIL2A.xml'


def sentinel():
    assets = {'product-metadata':{'href':MTD}}
    xml = '<root><PRODUCT_URI>'+S2+'.SAFE</PRODUCT_URI><PROCESSING_BASELINE>05.10</PROCESSING_BASELINE>'
    for k, scale in [('B03',10),('B11',20),('SCL',20)]:
        path = f'GRANULE/L2A_T50SLE_A041356_20230524T030218/IMG_DATA/R{scale}m/T50SLE_20230524T025531_{k}_{scale}m'
        xml += f'<IMAGE_FILE>{path}</IMAGE_FILE>'
        assets[k] = {'href':ROOT+path+'.tif','proj:transform':[scale,0,300000,0,-scale,4000020],
                     'proj:shape':[109800//scale]*2}
    xml += '<BOA_QUANTIFICATION_VALUE>10000</BOA_QUANTIFICATION_VALUE>'
    xml += '<BOA_ADD_OFFSET band_id="2">-1000</BOA_ADD_OFFSET><BOA_ADD_OFFSET band_id="11">-1000</BOA_ADD_OFFSET></root>'
    item = dict(collection='sentinel-2-l2a',id=PC_KEY,assets=assets,
                properties={'proj:epsg':32650,'s2:product_uri':S2+'.SAFE','s2:processing_baseline':'05.10'})
    return item,xml.encode()


def landsat():
    bands = ['green','swir16','qa_pixel','qa_radsat']
    files = ['SR_B3','SR_B6','QA_PIXEL','QA_RADSAT']
    return dict(id=KEY, collection='landsat-c2-l2', properties={'proj:epsg':32650,'proj:transform':list(T)[:6]},
                assets={k:{'href':f'https://example.invalid/{L8[:-3]}_{f}.TIF'} for k,f in zip(bands,files)})


class WaterTests(unittest.TestCase):
    @patch('sentinel_cog.read',side_effect=hub.CatalogUnavailable('timeout'))
    @patch('hub._fetch')
    @patch('water.build_opener')
    @patch('water._pc_window')
    def test_sentinel_fallback(self, window, opener, fetch, primary):
        item,xml = sentinel()
        fetch.side_effect=[item,{'href':MTD+'?temporary'}]
        opener.return_value.open.return_value=BytesIO(xml)
        def block(collection, key, bands, t, w, h, epsg):
            self.assertEqual((collection,key,epsg),('sentinel-2-l2a',PC_KEY,32650))
            if bands==['B03']:
                self.assertEqual((w,h,t.a),(966,542,10))
                a=np.full((1,h,w),2000,dtype='uint16')
                a[0,100,100]=0
            else:
                self.assertEqual(bands,['B11','SCL'])
                self.assertEqual((w,h,t.a),(483,271,20))
                a=np.full((2,h,w),1500,dtype='uint16')
                a[1]=6
                a[1,50,51]=7
            return a
        window.side_effect=block
        stats,_,tif=water.extract(S2,BBOX,0.25)
        primary.assert_called_once_with(S2,BBOX)
        self.assertEqual(stats['valid'],stats['total']-2)
        self.assertEqual(stats['water'],stats['valid'])
        self.assertEqual(stats['item'],PC_KEY)
        self.assertIn('Microsoft',stats['provider'])
        with MemoryFile(tif) as mem, mem.open() as ds:
            self.assertEqual(ds.tags()['provider'],stats['provider'])
            self.assertEqual(ds.tags()['product_id'],S2)
            self.assertEqual(ds.read(1)[50,50:53].tolist(),[255,255,1])

    @patch('water._pc_window')
    @patch('hub._fetch')
    @patch('water.build_opener')
    def test_sentinel_refuses_other_versions_and_unverified_radiometry(self,opener,fetch,window):
        for case in ['product','asset','xml','baseline','offset','scale','redirect','grid']:
            item,xml=sentinel()
            signed=MTD+'?temporary'
            if case=='product':item['properties']['s2:product_uri']='other.SAFE'
            if case=='asset':item['assets']['SCL']['href']=ROOT+'other.tif'
            if case=='xml':xml=xml.replace(S2.encode(),b'other')
            if case=='baseline':item['properties']['s2:processing_baseline']='04.00'
            if case=='offset':xml=xml.replace(b'band_id="2"',b'band_id="3"')
            if case=='scale':xml=xml.replace(b'10000',b'0')
            if case=='redirect':signed='https://example.invalid/metadata.xml'
            if case=='grid':item['assets']['B03']['proj:transform'][2]+=1
            opener.return_value.open.return_value=BytesIO(xml)
            fetch.side_effect=[item,{'href':signed}]
            with self.subTest(case=case),self.assertRaises(ValueError):
                water._sentinel_pc(S2,BBOX)
        window.assert_not_called()

    @patch('sentinel_cog.read',side_effect=ValueError('范围超出 Sentinel-2 瓦片，请缩小到单个瓦片内。'))
    @patch('hub._fetch')
    def test_sentinel_local_validation_never_retries(self,fetch,primary):
        with self.assertRaisesRegex(ValueError,'瓦片'):
            water.extract(S2,BBOX,0)
        fetch.assert_not_called()

    @patch('water._pc_window')
    @patch('hub._fetch')
    def test_sentinel_unavailable_version(self,fetch,window):
        missing=ValueError('HTTP 404')
        missing.__cause__=water.HTTPError('https://example.invalid',404,'Missing',{},None)
        fetch.side_effect=[{'features':[]},missing]
        with self.assertRaisesRegex(ValueError,'同一完整版本'):
            water.extract(S2,BBOX,0)
        self.assertEqual(fetch.call_count,2)
        self.assertTrue(fetch.call_args.args[0].endswith('/'+PC_KEY))
        window.assert_not_called()

    def test_mask_and_missing(self):
        a = np.array([[1., 2., 3., 0., 0., -.1, 1., np.nan]])
        b = np.array([[2., 2., 2., 0., 2., 1., 0., 1.]])
        keep = np.ones_like(a, dtype=bool)
        keep[0,6] = False
        result = water.classify(a, b, keep, 0)
        self.assertEqual(result.tolist(), [[0,0,1,255,0,255,255,255]])
        with self.assertRaisesRegex(ValueError, '无有效'):
            water.classify(a, b, ~np.ones_like(keep), 0)

    def test_grid_on_native_pixels(self):
        t, w, h = water.grid(BBOX,32650,T)
        self.assertEqual((t.c,t.f,w,h), (330345,3923895,322,180))
        with self.assertRaisesRegex(ValueError, '1024'):
            water.grid('115,35,116,36',32650,T)

    @patch('hub._fetch')
    @patch('water.build_opener')
    def test_product_and_threshold(self, opener, fetch):
        for sid, threshold in [('http://example.invalid',0),(L8, -2),(L8,'NaN')]:
            with self.assertRaises(ValueError):
                water.extract(sid,BBOX,threshold)
        fetch.assert_not_called()
        item = landsat()
        item['assets']['swir16']['href'] = 'https://example.invalid/other.TIF'
        fetch.return_value = item
        with self.assertRaisesRegex(ValueError, '版本'):
            water.extract(L8,BBOX,0)
        opener.assert_not_called()

    @patch('hub._fetch')
    @patch('water.build_opener')
    def test_qa_scale_geotiff_and_comparison(self, opener, fetch):
        fetch.return_value = landsat()
        t, w, h = water.grid(BBOX,32650,T)
        stack = np.zeros((4,h,w),dtype='uint16')
        stack[0] = 12000
        stack[1] = 10000
        stack[2,66,10:16] = [1,2,4,8,16,32]
        stack[3,66,16] = 1
        stack[0,66,17] = 0
        stack[1,66,18] = 13000
        with MemoryFile() as mem:
            with mem.open(driver='GTiff',width=w,height=h,count=4,dtype='uint16',transform=t,crs='EPSG:32650') as ds:
                ds.write(stack)
            opener.return_value.open.return_value = BytesIO(mem.read())
        stats, png, tif = water.extract(L8,BBOX,0.2)
        self.assertTrue(png.startswith(b'\x89PNG'))
        self.assertEqual(stats['valid'],stats['total']-8)
        self.assertEqual(stats['water'],stats['valid']-1)
        with MemoryFile(tif) as mem, mem.open() as ds:
            self.assertEqual(ds.nodata,255)
            self.assertEqual(ds.tags()['product_id'],L8)
            self.assertEqual(ds.crs.to_epsg(),32650)
            self.assertEqual(ds.transform,t)
            self.assertEqual(ds.read(1)[66,10:20].tolist(),[255]*8+[0,1])
        comparison, view, output = geo.analyze(tif,tif,{'mode':'mask'})
        self.assertEqual(water.Image.open(BytesIO(view)).getpixel((10,66)),(188,198,208,255))
        with MemoryFile(output) as mem, mem.open() as ds:
            self.assertIn(L8,ds.tags()['water_scenes'])
        self.assertEqual(comparison['valid'],stats['valid'])
        self.assertEqual(comparison['roi_pixels'],stats['total'])
        self.assertEqual(comparison['water_scenes'][1]['product_id'],L8)
        self.assertAlmostEqual(comparison['before'], stats['area'])
        self.assertEqual(comparison['delta'],0)
