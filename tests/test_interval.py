import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from interval import totals

class TestDates(unittest.TestCase):
    def setUp(self):
        self.data=[{'站名':'甲','日期':d,'流量(m³/s)':100,'含沙量(kg/m³)':2}
            for d in ['2024-02-28','2024-02-29','2024-03-01']]
    def test_boundaries(self):
        r=totals(self.data,'2024-02-28','2024-03-01')['summary'][0]
        self.assertEqual(r['间隔天数'],2)
        self.assertEqual(r['按流量和含沙量估算日'],2)
        self.assertAlmostEqual(r['区间输沙量_万t'],3.456)
        self.assertAlmostEqual(r['区间径流量_亿m3'],.1728)
    def test_missing(self):
        self.data[1]['含沙量(kg/m³)']=''
        r=totals(self.data,'2024-02-28','2024-03-01')
        self.assertEqual(len(r['missing']),1)
        self.assertIsNone(r['summary'][0]['区间输沙量_万t'])
        self.assertEqual(r['summary'][0]['径流有效日'],2)
    def test_station(self):
        with self.assertRaises(ValueError):totals(self.data,'2024-02-28','2024-03-01','乙')
