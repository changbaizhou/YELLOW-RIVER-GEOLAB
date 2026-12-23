import json
import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import migration_geometry
from affine import Affine


T = Affine(10, 0, 330000, 0, -10, 3920000)


def frame(year=2020, top=7, bottom=11, center=8.5, path=None):
    mask = np.zeros((20, 20), dtype="uint8")
    mask[top:bottom] = 1
    points = path or [(.5,center), (8.5,center), (19.5,center)]
    return dict(date=f"{year}-05-01", year=year, pixel=10, mask=mask, transform=T,
                axis={"center":[T @ p for p in points]})


def line(x=8.5, end=None, start=None):
    a,b = T @ (start or (x,0)), T @ (end or (x,20))
    return {"断面编号":str(x),"沿程_m":10*x,"起点X":a[0],"起点Y":a[1],"终点X":b[0],"终点Y":b[1]}


class MigrationTest(unittest.TestCase):
    def compare(self, a, b, lines=None, direction="east"):
        out = migration_geometry.compare(a,b,lines or [line()],direction)
        json.dumps(out,allow_nan=False)
        return out

    def test_translation_and_actual_days(self):
        a,b = frame(),frame(2021,5,9,6.5)
        b["date"] = "2021-06-01"
        b["axis"]["center"].reverse()
        for section in [line(),line(start=(8.5,20),end=(8.5,0))]:
            row = self.compare(a,b,[section])["rows"][0]
            self.assertEqual(row["质量标记"],"完整覆盖")
            for field in ("中心线","左岸","右岸"):
                self.assertEqual(row[field+"位移_m"],20)
                self.assertAlmostEqual(row[field+"速率_m年"],20*365.2425/396,places=3)
            self.assertEqual(row["前期中心Y"],T.f-85)
            self.assertEqual(row["后期左岸Y"],T.f-50)
            self.assertEqual(row["后期右岸Y"],T.f-90)

    def test_center_distinct_from_midpoint_and_downstream_flip(self):
        a,b = frame(),frame(2021,4,12,8.5)
        for direction, expected in (("east",(0,30,-10)),("west",(0,10,-30))):
            row = self.compare(a,b,direction=direction)["rows"][0]
            self.assertEqual(tuple(row[k+"位移_m"] for k in ("中心线","左岸","右岸")),expected)

    def test_northward_stream(self):
        a,b = frame(),frame(2022,9,13,10.5)
        for f in (a,b):
            f["mask"] = f["mask"].T
            f["axis"]["center"] = [T @ (x,y) for y,x in [~T @ p for p in f["axis"]["center"]]]
        for direction, expected in (("north",-20),("south",20)):
            row = self.compare(a,b,[line(start=(0,9),end=(20,9))],direction)["rows"][0]
            self.assertEqual(row["中心线位移_m"],expected)
            self.assertEqual(row["左岸位移_m"],expected)
        self.assertIn("下游方向",self.compare(a,b)["rows"][0]["质量标记"])

    def test_separate_water_and_missing_data(self):
        a,b = frame(),frame(2021)
        b["mask"][2:4] = 1
        r = self.compare(a,b)["rows"][0]
        self.assertIn("多段水体",r["质量标记"])
        self.assertEqual(r["左岸位移_m"],0)
        for pos, value, reason in [(0,1,"端点"),(9,255,"缺测"),(16,255,"缺测"),(8,0,"水体")]:
            b = frame(2021)
            b["mask"][pos] = value
            row = self.compare(a,b)["rows"][0]
            self.assertIn(reason,row["质量标记"])
            for key in ("中心线位移_m","后期左岸X","右岸速率_m年"):
                self.assertIsNone(row[key])

    def test_ambiguous_intersections(self):
        for path,reason in [
            ([(1,8),(11,9),(6,9),(18,10)],"多交点"),
            ([(1,8),(8.5,8.5),(8.5,9),(18,10)],"重叠"),
            ([(1,8),(8.5,8.5),(7,9)],"相切"),
            ([(1,8),(8.5,8.5)],"端点"),
            ([(1,8),(7,8.5)],"未相交"),
            ([(1,8),(8,7),(9,10),(18,10)],"交角")]:
            with self.subTest(reason=reason):
                row = self.compare(frame(),frame(2021,path=path))["rows"][0]
                self.assertIsNone(row["中心线位移_m"])
                self.assertIn(reason,row["质量标记"])

    def test_same_limits_and_clipped_path(self):
        a = frame()
        b = frame(2021,3,16,path=[(1,8.5),(2.5,8.5),(9.5,12.5),(16.5,8.5),(19,8.5)])
        out = self.compare(a,b,[line(x) for x in (.8,2.5,8.5,16.5,19.2)])
        self.assertEqual(out["limits"],["2.5","16.5"])
        self.assertEqual(out["chord"],[140,140])
        self.assertAlmostEqual(out["span"][1],20*math.sqrt(65),places=3)
        self.assertEqual(out["sinuosity"][0],1)
        self.assertAlmostEqual(out["sinuosity"][1],math.sqrt(65)/7,places=5)
        one = self.compare(a,b)
        self.assertEqual(one["sinuosity"],[None,None])
        self.assertEqual(one["limits"],[])

    def test_reversed_intersection_order(self):
        a,b = frame(),frame(2021,11,15,12.5)
        out = self.compare(a,b,[line(4,end=(14,20)),line(14,end=(4,20))])
        self.assertTrue(all(row["质量标记"]=="完整覆盖" for row in out["rows"]))
        self.assertEqual(out["sinuosity"],[None,None])
        self.assertEqual(out["limits"],[])

    def test_diagonal_45_degree_corner_crossing(self):
        a,b = frame(),frame(2022,5,9,6.5)
        for section in (line(start=(0,0),end=(20,20)),line(start=(20,20),end=(0,0))):
            row = self.compare(a,b,[section])["rows"][0]
            self.assertEqual(row["质量标记"],"完整覆盖")
            self.assertAlmostEqual(row["中心线位移_m"],20*math.sqrt(2),places=3)
            self.assertEqual((row["后期左岸X"],row["后期左岸Y"]),T @ (5,5))
            self.assertEqual((row["前期右岸X"],row["前期右岸Y"]),T @ (11,11))

    def test_duplicate_vertices_and_thin_water(self):
        a = frame(path=[(1,8.5),(8.5,8.5),(8.5,8.5),(19,8.5)])
        row = self.compare(a,frame(2021))["rows"][0]
        self.assertEqual(row["中心线位移_m"],0)
        thin = self.compare(a,frame(2021,8,9))["rows"][0]
        self.assertIn("不足两像元",thin["质量标记"])
        self.assertIsNone(thin["左岸位移_m"])

    def test_corner_only_contact_does_not_extend_water(self):
        a,b = frame(),frame(2021)
        b["mask"][6,6] = 1
        b["mask"][7,6] = 0
        row = self.compare(a,b,[line(start=(0,0),end=(20,20))])["rows"][0]
        self.assertIn("角点",row["质量标记"])
        self.assertIsNone(row["左岸位移_m"])

    def test_opposite_local_downstream(self):
        # 两个向东流的弯道，测线只经过其中一条河的局部向西段。
        turn = frame(2021,3,15,path=[(1,4),(13,4),(13,9),(6,9),(6,14),(18,14)])
        turn["mask"][:7,8] = turn["mask"][11:,8] = 0
        section = line(start=(8.5,5),end=(8.5,13))
        row = self.compare(frame(),turn,[section])["rows"][0]
        self.assertIn("下游方向相反",row["质量标记"])
        self.assertIsNone(row["右岸速率_m年"])

    def test_invalid_grid_or_time(self):
        with self.assertRaises(ValueError):
            self.compare(frame(),frame(2019))
        b = frame(2021)
        b["transform"] = T @ Affine.translation(0,1)
        with self.assertRaises(ValueError):
            self.compare(frame(),b)
