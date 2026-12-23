import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fixed_width
from rasterio.transform import from_origin


T = from_origin(330000, 3920000, 10, 10)


def section(a=(2, 2.5), b=(4, 2.5), station=300):
    return dict(points=[T @ a, T @ b], width=math.dist(a, b)*10, chainage=station)


def frame(year, values, sections=None, margin=0):
    mask = np.asarray(values, dtype="uint8")
    if mask.ndim == 1:
        mask = np.tile(mask, (5, 1))
    inside = np.ones(mask.shape, dtype=bool)
    if margin:
        inside[:, :margin] = inside[:, -margin:] = False
    return dict(year=year, mask=mask, transform=T, inside=inside,
                axis={"sections":sections} if sections else None)


class FixedWidthTest(unittest.TestCase):
    def test_migration_multiple_segments_and_clipped_extent(self):
        a = frame(2004, [255,0,1,1,0,1,1,0,255], [section()], 1)
        b = frame(2005, [255,0,0,0,1,1,1,0,255], [section((5,1), (5,3))], 1)
        c = frame(2006, [255,0,0,0,0,0,0,0,255], margin=1)
        rows = fixed_width.measure([a,b,c])["rows"]
        self.assertEqual([r["水面总交长_m"] for r in rows], [40,30,0])
        self.assertEqual([r["较基年变化_m"] for r in rows], [0,-10,-40])
        self.assertEqual([r["连续段数"] for r in rows], [2,1,0])
        self.assertIn("多段", rows[0]["质量标记"])
        self.assertIn("未检出", rows[2]["质量标记"])
        for r in rows:
            self.assertEqual((r["基年"],r["断面编号"],r["全期可比"]), (2004,"F001","是"))
            self.assertEqual((r["起点X"],r["终点X"],r["起点Y"],r["终点Y"]),
                             (330010,330080,3919975,3919975))
            self.assertEqual((r["测线全长_m"],r["有效覆盖率_pct"]), (70,100))

    def test_no_data_and_edge_cutoff(self):
        frames = [frame(2000,[0,0,1,1,0,0], [section()]),
                  frame(2001,[0,0,1,1,0,255]), frame(2002,[0,1,255,1,0,0]),
                  frame(2003,[0,0,1,1,1,1]), frame(2004,[255]*6)]
        rows = fixed_width.measure(frames)["rows"]
        self.assertEqual(rows[0]["水面总交长_m"], 20)
        self.assertAlmostEqual(rows[1]["有效覆盖率_pct"], 83.333, places=3)
        self.assertIn("缺测",rows[1]["质量标记"])
        self.assertIn("端点",rows[3]["质量标记"])
        self.assertTrue(all(r["全期可比"] == "否" for r in rows))
        for row in rows[1:]:
            self.assertIsNone(row["水面总交长_m"])
            self.assertIsNone(row["较基年变化_m"])

    def test_diagonal_corners_and_reversal(self):
        mask = np.zeros((7,7),dtype="uint8")
        mask[2:5,2:5] = 1
        a = frame(2020, mask, [section((2,2),(5,5)),section((5,5),(2,2),600)])
        rows = fixed_width.measure([a])["rows"]
        self.assertEqual(len(rows),2)
        for row in rows:
            self.assertAlmostEqual(row["水面总交长_m"], 30*math.sqrt(2),places=3)
            self.assertEqual(row["连续段数"],1)
        self.assertEqual(rows[1]["沿程_m"],600)

    def test_first_usable_year(self):
        a = frame(2000,[0,1,1,0,0,0])
        b = frame(2001,[0,0,1,1,0,255],[section()])
        c = frame(2002,[0,0,1,1,0,0],[dict(width=None,points=[]),section()])
        rows = fixed_width.measure([a,b,c])["rows"]
        self.assertEqual([r["基年"] for r in rows],[2002]*3)
        self.assertEqual([r["年份"] for r in rows],[2000,2001,2002])
        self.assertEqual([r["水面总交长_m"] for r in rows],[20,None,20])

    def test_no_usable_section(self):
        for frames in ([],[frame(2004,[0,1,0])],[frame(2005,[1]*5, [section()])]):
            result = fixed_width.measure(frames)
            self.assertEqual(result["rows"],[])
            self.assertTrue(result["notes"])

    def test_mismatch_rejected(self):
        a = frame(2000,[0,0,1,1,0,0],[section()])
        b = frame(2001,[0,0,1,1,0,0])
        b["transform"] = from_origin(330005,3920000,10,10)
        with self.assertRaises(ValueError):
            fixed_width.measure([a,b])
