import json
import math
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import river_axis
from affine import Affine


T = Affine(10, 0, 300000, 0, -10, 3910000)
Y, X = np.mgrid[:160, :240]
RIVER = (Y >= 32) & (Y < 62)


class RiverAxisTest(unittest.TestCase):
    def measure(self, mask, step=100):
        a = mask.astype(np.uint8)
        original = a.copy()
        result = river_axis.analyze(a, T, step)
        np.testing.assert_array_equal(a, original)
        json.dumps(result, allow_nan=False)
        self.assertGreater(result['length'], 0)
        along = [s['chainage'] for s in result['sections']]
        self.assertGreater(along[0], 0)
        self.assertLess(along[-1], result['length'])
        np.testing.assert_allclose(np.diff(along), step, atol=.001)
        for section in result['sections']:
            if section['width'] is not None:
                self.assertAlmostEqual(math.dist(*section['points']), section['width'], delta=.002)
            else:
                self.assertEqual(section['points'], [])
                self.assertNotEqual(section['flag'], '完整覆盖')
        for x, y in result['center']:
            col, row = ~T @ (x, y)
            self.assertEqual(a[int(row), int(col)], 1)
        return result

    def test_horizontal(self):
        out = self.measure(RIVER)
        self.assertLess(out['center'][0][0], out['center'][-1][0])
        for row in out['sections']:
            self.assertEqual(row['flag'], '完整覆盖')
            self.assertEqual(row['width'], 300.)
            self.assertEqual({p[1] for p in row['points']}, {T.f - 320, T.f - 620})

    def test_vertical(self):
        out = self.measure((X >= 30) & (X < 59))
        self.assertGreater(out['center'][0][1], out['center'][-1][1])
        self.assertTrue(all(row['width'] == 290 for row in out['sections']))

    def test_diagonal(self):
        result = self.measure(abs(X-Y) < 10)
        widths = [s['width'] for s in result['sections'] if s['width']]
        self.assertGreater(len(widths), 15)
        # 45° 斜向水带的法线宽为 19 个行间距的法向投影，像元边缘呈阶梯状。
        np.testing.assert_allclose(widths, 190/math.sqrt(2), atol=10)

    def test_curved(self):
        radius = np.hypot(X-120, Y-115)
        result = self.measure((abs(radius-75) < 10) & (Y < 115))
        self.assertGreater(result['length'], 2000)
        widths = [s['width'] for s in result['sections'] if s['width']]
        self.assertGreater(len(widths), 15)
        np.testing.assert_allclose(widths, 200, atol=12)

    def test_island_and_disconnected_pool(self):
        river = RIVER & ~((X>95) & (X<150) & (Y>48) & (Y<53))
        result = self.measure(river | (np.hypot(X-70, Y-119) < 20))
        split = [s['width'] for s in result['sections'] if '多段' in s['flag']]
        self.assertGreater(len(split), 3)
        np.testing.assert_allclose(split, 170, atol=5)

    def test_long_narrow_branch(self):
        result = self.measure(RIVER | ((X>110) & (X<117) & (Y>32)))
        first, last = result['center'][0], result['center'][-1]
        self.assertGreater(last[0]-first[0], 2000)
        self.assertEqual(first[1], last[1])
        self.assertTrue(any(row['flag'] == '边界截断' for row in result['sections']))
        self.assertTrue(all(row['width'] in (None, 300) for row in result['sections']))

    def test_branch_along_transect(self):
        result = self.measure(RIVER | ((X>=110) & (X<127) & (Y>=20) & (Y<145)))
        self.assertTrue(any('支汊' in s['flag'] for s in result['sections']))
        self.assertTrue(all(row['width'] in (None, 300) for row in result['sections']))

    def test_nodata_at_bank(self):
        result = self.measure(np.where((Y==62) & (X>80) & (X<156), 255, RIVER))
        gap = [s for s in result['sections'] if s['width'] is None]
        self.assertGreater(len(gap), 3)
        self.assertTrue(all(s['flag'] == '岸线缺测' for s in gap))
        self.assertTrue(any(s['width'] == 300 for s in result['sections']))

    def test_truncated_and_thin(self):
        for river, flag in [(Y<30, '边界截断'), (Y==50, '水宽不足两像元')]:
            rows = self.measure(river)['sections']
            self.assertTrue(all(s['width'] is None and s['flag'] == flag for s in rows))

    def test_invalid(self):
        for m in (np.zeros((15,15)), np.full((12,12),255), np.full((12,12),2),
                  np.hypot(X-120,Y-80)<65, np.zeros((1025,1)), np.eye(100)):
            with self.assertRaises(ValueError):
                river_axis.analyze(m, T, 100)
        for t, spacing in [(T, 29), (T, None), (T, np.nan), (T, np.inf), (T @ Affine.scale(2,1), 100)]:
            with self.assertRaises(ValueError):
                river_axis.analyze(RIVER, t, spacing)


if __name__ == '__main__':
    unittest.main()
