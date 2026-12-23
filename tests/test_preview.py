from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import preview

L8='LC08_L2SP_123036_20240526_20240610_02_T1_SR'
L5='LT05_L2SP_123036_19890526_20200917_02_T1_SR'
S2='S2A_MSIL2A_20240531T030531_N0510_R075_T50SLE_20240531T085652'
UID='fd05b727-8fc8-453e-aa9d-b9c3a17d6d7f'

def picture(fmt='PNG'):
    data=BytesIO()
    Image.new('RGB',(80,90),'teal').save(data,fmt)
    return data.getvalue()

def catalog(sid,files):
    return json.dumps({'id':sid,'assets':{k:{'href':v} for k,v in files.items()}}).encode()

def landsat(sid):
    key='_'.join(sid.split('_')[:4]+sid.split('_')[5:7])
    bands=(4,3,2) if sid==L8 else (3,2,1)
    return catalog(key,dict(zip(('red','green','blue'),[f'https://example.invalid/{sid}_B{n}.TIF' for n in bands])))

class PreviewTests(unittest.TestCase):
    def setUp(self):
        preview.preview.cache_clear()
        self.addCleanup(preview.preview.cache_clear)

    @patch('preview._read')
    def test_landsat_and_cache(self,read):
        for sid in (L8,L5):
            read.reset_mock()
            read.side_effect=[landsat(sid),picture()]
            res=preview.preview(sid)
            self.assertEqual((res['sid'],res['width'],res['height'],res['mime']),(sid,80,90,'image/png'))
            self.assertIn('&assets=red&assets=green&assets=blue',res['url'])
            self.assertIn('planetarycomputer.microsoft.com/api/data/',res['url'])
            self.assertEqual(preview.preview(sid),res)
            self.assertEqual(read.call_count,2)

    @patch('preview._read')
    def test_processing_date_mismatch(self,read):
        read.return_value=landsat(L8).replace(b'20240610',b'20240609')
        with self.assertRaisesRegex(ValueError,'版本'):
            preview.preview(L8)
        self.assertEqual(read.call_count,1)

    @patch('preview._read')
    def test_bad_inputs_do_not_fetch(self,read):
        for sid in ('https://example.invalid',L8+'/../data','EX-01',S2+'?other','',L8+'\n'):
            with self.assertRaises(ValueError):preview.preview(sid)
        read.assert_not_called()

    @patch('preview._read')
    def test_sentinel_fallback_and_fixed_domains(self,read):
        item=catalog(S2,{'thumbnail':f'https://example.invalid/odata/v1/Assets({UID})/$value'})
        read.side_effect=[item,ValueError('timeout'),picture('JPEG')]
        r=preview.preview(S2)
        self.assertEqual(r['mime'],'image/jpeg')
        self.assertEqual(r['url'],f'https://zipper.dataspace.copernicus.eu/odata/v1/Assets({UID})/$value')
        self.assertIn('download.dataspace.copernicus.eu',read.call_args_list[1].args[0])

    @patch('hub._fetch')
    @patch('preview.build_opener')
    def test_sentinel_odata_on_stac_outage(self,opener,fetch):
        quicklook={'Type':'QUICKLOOK','Id':UID,'DownloadLink':'https://example.invalid/file'}
        fetch.return_value={'value':[{'Name':S2+'.SAFE','Assets':[{'Type':'OTHER'},quicklook]}]}
        request=opener.return_value.open
        for error in (TimeoutError(),HTTPError('',503,'unavailable',{},None)):
            preview.preview.cache_clear()
            request.side_effect=[error,BytesIO(picture('JPEG'))]
            result=preview.preview(S2)
            self.assertEqual(result['url'],f'https://download.dataspace.copernicus.eu/odata/v1/Assets({UID})/$value')
            self.assertEqual(result['sid'],S2)
            self.assertEqual(preview.preview(S2),result)
            endpoint,params=fetch.call_args.args[:2]
            self.assertEqual(endpoint,'https://catalogue.dataspace.copernicus.eu/odata/v1/Products')
            self.assertEqual(params['$filter'],f"Name eq '{S2}.SAFE'")
            self.assertEqual(params['$expand'],'Assets')
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(request.call_count,4)

    @patch('hub._fetch')
    @patch('preview.build_opener')
    def test_sentinel_odata_rejects_wrong_or_ambiguous_products_and_assets(self,opener,fetch):
        product={'Name':S2+'.SAFE','Assets':[{'Type':'QUICKLOOK','Id':UID}]}
        request=opener.return_value.open
        request.side_effect=TimeoutError()
        for rows in ([],[product,product],[dict(product,Name=S2[:-1]+'3.SAFE')],
                     [dict(product,Assets=[{'Type':'OTHER','Id':UID}])],
                     [dict(product,Assets=[{'Type':'QUICKLOOK','Id':UID+'/other'}])]):
            fetch.return_value={'value':rows}
            with self.assertRaises(ValueError):preview.preview(S2)
        self.assertEqual(fetch.call_count,5)
        self.assertEqual(request.call_count,5)

    @patch('hub._fetch')
    @patch('preview.build_opener')
    def test_sentinel_no_odata_on_not_found_or_id_mismatch(self,opener,fetch):
        request=opener.return_value.open
        request.side_effect=[HTTPError('',404,'not found',{},None),BytesIO(catalog(L8,{}))]
        with self.assertRaisesRegex(ValueError,'404'):preview.preview(S2)
        with self.assertRaisesRegex(ValueError,'编号'):preview.preview(S2)
        fetch.assert_not_called()

    @patch('preview._read')
    def test_reject_html_and_can_retry(self,read):
        read.side_effect=[landsat(L8),b'<html>Login</html>',landsat(L8),picture()]
        with self.assertRaisesRegex(ValueError,'图像'):preview.preview(L8)
        self.assertEqual(preview.preview(L8)['mime'],'image/png')

    @patch('preview._read')
    def test_sentinel_wrong_id_or_missing_thumbnail(self,read):
        for item in (catalog(L8,{}),catalog(S2,{}),catalog(S2,{'thumbnail':'https://invalid/test.png'})):
            read.return_value=item
            with self.assertRaises(ValueError):preview.preview(S2)
        self.assertEqual(read.call_count,3)

    @patch('preview.build_opener')
    def test_limit(self,opener):
        opener.return_value.open.return_value=BytesIO(b'12345')
        with self.assertRaisesRegex(ValueError,'过大'):preview._read('https://example.invalid',4)
