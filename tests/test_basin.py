"""流域底图资源和下游七站的空间一致性。"""
import json
from pathlib import Path
import unittest

from PIL import Image


WEB = Path(__file__).resolve().parents[1] / 'web'


class BasinTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((WEB / 'basin.json').read_text('utf-8'))

    def test_layers(self):
        for coords in [self.data[k] for k in ('basin', 'river', 'study')] + self.data['branches']:
            self.assertEqual(len(coords) % 2, 0)
            self.assertGreaterEqual(len(coords), 4)
            self.assertTrue(all(92 < x < 123 for x in coords[::2]))
            self.assertTrue(all(29 < y < 45 for y in coords[1::2]))
        river = self.data['river']
        self.assertLess(river[0], 98)
        self.assertGreater(river[-2], 119)
        self.assertEqual(self.data['basin'][:2], self.data['basin'][-2:])
        for src, west, north, east, south in self.data['terrain']:
            self.assertLess(west, east)
            self.assertLess(north, south)
            with Image.open(WEB / src) as image:
                image.verify()

    def test_seven_sites_upstream_to_downstream(self):
        sites = self.data['stations']
        self.assertEqual([s['name'] for s in sites], '花园口 夹河滩 高村 孙口 艾山 泺口 利津'.split())
        coords = self.data['study']
        line = list(zip(coords[::2], coords[1::2]))
        prev = -1
        for s in sites:
            distance, index = min(((x-s['lon'])**2 + (y-s['lat'])**2, i)
                                  for i, (x, y) in enumerate(line))
            self.assertLess(distance, 0.03**2)
            self.assertGreater(index, prev)
            prev = index
