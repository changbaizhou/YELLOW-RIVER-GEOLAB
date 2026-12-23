import io
import json
from pathlib import Path
import ssl
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import hub

S2 = 'S2A_MSIL2A_20240531T030531_N0510_R075_T50SLE_20240531T085652'
L8 = 'LC08_L2SP_123036_20240526_20240610_02_T1_SR'
TIME = '2024-05-31T03:05:31Z'
LIVE = {'features': [{'id': S2, 'properties': {'datetime': TIME, 'eo:cloud_cover': 66.78, 'platform': 'sentinel-2a'}}]}


class CatalogTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name)/'lab.sqlite'
        app.init(self.path)

    def search(self, pid=1, offline=False, **kwargs):
        opts = dict(sensor='sentinel', start='2024-05-01', end='2024-05-31', limit='50', bbox=hub.BBOX)
        opts.update(kwargs)
        db = app.database(self.path)
        try:
            with db:
                return app.process(db, dict(op='search', pid=pid, opts=opts, offline=offline), {})
        finally:
            db.close()

    @patch('hub.time.sleep')
    @patch('hub.urllib.request.build_opener')
    def test_tls_retry(self, opener, sleep):
        request = opener.return_value.open
        request.side_effect = [URLError(ssl.SSLEOFError()), io.BytesIO(json.dumps(LIVE).encode())]
        result = self.search()
        self.assertEqual(result['meta']['retrieval']['mode'], 'retry')
        self.assertEqual(request.call_count, 2)
        self.assertEqual(result['rows'][0]['影像ID'], S2)

    @patch('hub.urllib.request.build_opener')
    def test_timeout_odata(self, opener):
        record = {'Name': S2 + '.SAFE', 'ContentDate': {'Start': TIME},
                  'Attributes': [{'Name': 'cloudCover', 'Value': 66.781777}]}
        request = opener.return_value.open
        request.side_effect = [TimeoutError(), io.BytesIO(json.dumps({'value': [record]}).encode())]
        result = self.search()
        self.assertEqual(result['meta']['retrieval']['provider'], 'Copernicus OData')
        self.assertEqual(result['rows'][0]['云量(%)'], 66.78)
        self.assertEqual(result['rows'][0]['过境时间(北京时间)'], '2024-05-31 11:05:31')
        url = hub.urllib.parse.unquote_plus(request.call_args.args[0].full_url)
        self.assertIn('ge 2024-04-30T16:00:00Z', url)
        self.assertIn('lt 2024-05-31T16:00:00Z', url)
        self.assertIn("POLYGON((115.132 35.397,", url)

    @patch('hub._fetch')
    def test_malformed_success_uses_backup(self, fetch):
        fetch.side_effect = [{'error':'temporarily unavailable'}, {'value':[]}]
        self.assertEqual(self.search()['meta']['retrieval']['mode'], 'backup')
        self.assertEqual(fetch.call_count, 2)

    @patch('hub._fetch')
    def test_landsat_version(self, fetch):
        def feature(sid):
            item = dict(collection='landsat-c2-l2', properties={'datetime':'2024-05-26T02:54:09Z'},
                        id='LC08_L2SP_123036_20240526_02_T1',
                        assets={band:{'href':f'https://example.invalid/{sid if n == 3 else L8}_B{n}.TIF'}
                                for band, n in zip(('red','green','blue'), (4,3,2))})
            return {'features':[item]}
        down = hub.CatalogUnavailable('USGS 不可用。')
        fetch.side_effect = [down, feature(L8.replace('0610','0611')), down, feature(L8)]
        with self.assertRaisesRegex(ValueError, '未返回可核对的产品'):
            self.search(sensor='landsat')
        result = self.search(sensor='landsat')
        self.assertEqual(result['meta']['retrieval']['mode'], 'backup')
        self.assertEqual(result['rows'][0]['影像ID'], L8)

    @patch('hub._fetch')
    def test_exact_cache_only(self, fetch):
        fetch.return_value = LIVE
        first = self.search()
        fetch.reset_mock()
        cached = self.search(offline=True, bbox='115.1320，35.397，115.237，35.444', limit=50)
        self.assertEqual(cached['rows'], first['rows'])
        self.assertEqual(cached['meta']['retrieval']['mode'], 'cache')
        self.assertEqual(cached['meta']['retrieval']['fetched'], first['meta']['retrieval']['fetched'])
        for opts in [dict(limit=51),dict(sensor='landsat'),dict(start='2024-04-30'),
                     dict(end='2024-06-01'),dict(bbox='115,35,116,36')]:
            with self.assertRaisesRegex(ValueError, '没有匹配'):
                self.search(offline=True, **opts)
        with self.assertRaisesRegex(ValueError, '经纬度'):
            self.search(bbox='x')
        fetch.assert_not_called()
        fetch.side_effect = hub.CatalogUnavailable('连接中断。')
        fallback = self.search()
        self.assertEqual(fallback['rows'], first['rows'])
        self.assertIn('中断', fallback['meta']['retrieval']['reason'])
        self.assertEqual(fallback['meta']['retrieval']['mode'], 'cache')
        with self.assertRaisesRegex(ValueError, '没有匹配'):
            self.search(end='2024-06-01')
        fetch.side_effect = None
        fetch.return_value = {'features':[]}
        self.assertEqual(self.search()['rows'], [])
        self.assertEqual(self.search(offline=True)['rows'], [])

    @patch('hub.urllib.request.build_opener')
    def test_no_retry_on_bad_request(self, opener):
        request = opener.return_value.open
        request.side_effect = HTTPError('https://example.invalid',400,'Bad request',{},None)
        with self.assertRaisesRegex(ValueError, 'HTTP 400'):
            self.search()
        request.assert_called_once()
