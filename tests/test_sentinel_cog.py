import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import geo
import numpy as np
import rasterio
import sentinel_cog as s2


SID = 'S2A_MSIL2A_20240508T025551_N0510_R032_T50SLE_20240508T064552'
ITEM = 'S2A_T50SLE_20240508T030143_L2A'
BBOX = '115.18,35.42,115.19,35.43'
BASE = ('https://e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com/'
        f'sentinel-2-c1-l2a/50/S/LE/2024/5/{ITEM}/')


class SentinelCogTest(unittest.TestCase):
    def setUp(self):
        self.t = rasterio.Affine(20, 0, 334400, 0, -20, 3922000)
        self.item = dict(id=ITEM, collection='sentinel-2-c1-l2a', assets={},
                         properties={'s2:product_uri': SID + '.SAFE', 'proj:epsg': 32650})
        self.data = {}
        self.fetch = patch('hub._fetch', return_value={'features': [self.item]}).start()
        self.http = patch('sentinel_cog.build_opener').start().return_value.open
        self.addCleanup(patch.stopall)
        self.http.side_effect = self.respond

    def respond(self, req, **kwargs):
        data = self.data[req.full_url]
        if req.get_method() == 'HEAD':
            out = io.BytesIO()
            out.headers = {'Content-Length': str(len(data))}
            return out
        lo, hi = map(int, req.get_header('Range')[6:].split('-'))
        out = io.BytesIO(data[lo:hi+1])
        out.status = 206
        out.headers = {'Content-Range': f'bytes {lo}-{hi}/{len(data)}'}
        return out

    def asset(self, key, name, array, size):
        url = BASE + name + '.tif'
        t = self.t @ rasterio.Affine.scale(size / 20)
        band = dict(nodata=0, data_type=str(array.dtype), spatial_resolution=size)
        if key != 'scl':
            band.update(scale=0.0001, offset=-0.1)
        self.item['assets'][key] = {'href': url, 'proj:shape': list(array.shape),
            'proj:transform': list(t)[:6], 'raster:bands': [band]}
        with rasterio.io.MemoryFile() as mem:
            with mem.open(driver='GTiff', height=array.shape[0], width=array.shape[1], count=1,
                          dtype=array.dtype, nodata=0, transform=t, crs=32650) as dst:
                dst.write(array, 1)
                if key != 'scl':
                    dst.scales, dst.offsets = (0.0001,), (-0.1,)
            self.data[url] = mem.read()

    def bands(self):
        green = np.full((256, 256), 2000, 'uint16')
        green[0, 0], green[1, 3] = 2400, 0
        swir = np.full((128, 128), 1200, 'uint16')
        swir[0, 2] = 0
        scl = np.full((128, 128), 6, 'uint8')
        scl[0, :8] = [4, 5, 6, 0, 3, 5, 6, 9]
        self.asset('green', 'B03', green, 10)
        self.asset('swir16', 'B11', swir, 20)
        self.asset('scl', 'SCL', scl, 20)

    def test_native_grid_reflectance_and_clear_pixels(self):
        self.bands()
        with patch('water.grid', return_value=(self.t, 8, 2)):
            green, swir, clear, t, epsg, item_id = s2.read(SID, BBOX)
        self.assertEqual((t, epsg, item_id), (self.t, 32650, ITEM))
        self.assertEqual((green.shape, swir.shape, clear.shape), ((2, 8),) * 3)
        self.assertAlmostEqual(float(green[0, 0]), 0.11)
        self.assertAlmostEqual(float(swir[0, 0]), 0.02)
        self.assertEqual(clear.dtype, np.bool_)
        np.testing.assert_array_equal(clear[0], [1, 0, 0, 0, 0, 1, 1, 0])

    def test_require_full_product_id(self):
        with self.assertRaises(ValueError):
            s2.read(SID + '/x', BBOX)
        self.fetch.assert_not_called()
        with self.assertRaises(ValueError):
            s2.read(SID[:-1] + '1', BBOX)
        self.http.assert_not_called()

    def test_reject_untrusted_asset_before_reading(self):
        self.bands()
        self.item['assets']['scl']['href'] = BASE.replace('amazonaws.com', 'amazonaws.com.invalid') + 'SCL.tif'
        with self.assertRaises(ValueError):
            s2.read(SID, BBOX)
        self.http.assert_not_called()

    def test_reject_wrong_http_range(self):
        self.bands()
        def wrong_range(req, **kwargs):
            out = self.respond(req)
            out.status = 200
            return out
        self.http.side_effect = wrong_range
        with patch('water.grid', return_value=(self.t, 8, 2)), self.assertRaisesRegex(ValueError, '字节范围'):
            s2.read(SID, BBOX)
        self.assertTrue(any(call.args[0].get_method() == 'GET' for call in self.http.call_args_list))

    def test_no_data_request_over_budget(self):
        self.bands()
        with patch('water.grid', return_value=(self.t, 8, 2)), patch.object(
                s2, '_BANDS', [('green', 'B03', 0), ('swir16', 'B11', 0), ('scl', 'SCL', 0)]):
            with self.assertRaisesRegex(ValueError, '超限'):
                s2.read(SID, BBOX)
        self.assertTrue(all(call.args[0].get_method() == 'HEAD' for call in self.http.call_args_list))

    def test_reject_input_outside_tile(self):
        self.bands()
        with patch('water.grid', return_value=(self.t, 140, 2)):
            with self.assertRaisesRegex(ValueError, '瓦片'):
                s2.read(SID, BBOX)
        self.http.assert_not_called()
