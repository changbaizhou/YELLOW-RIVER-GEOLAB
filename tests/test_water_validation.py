import csv
import math
from io import BytesIO, StringIO
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import geo
from rasterio.transform import from_origin
import water_validation as validation


def frame(mask,year=2023):
    return dict(mask=np.array(mask,dtype="uint8"), transform=from_origin(330000,3920000,30,30),
                date=f"{year}-05-10", sid=f"LC08_L2SP_123036_{year}0510_{year}0514_02_T1_SR",
                crs="EPSG:32650")


def labeled(points):
    predicted = {p["样点编号"]:p["判定类别"] for p in points}
    refs = validation.blind(points)
    for row in refs:
        row["参考类别"] = predicted[row["样点编号"]]
    return refs


class ValidationTests(unittest.TestCase):
    def test_interior_and_diagonal_edges(self):
        a = frame([[1,1,1,1],[1,0,0,1],[1,1,255,1],[1,1,1,1]])
        rows = validation.samples(a)
        self.assertEqual(len(rows),15)
        by_xy = {(r["X"],r["Y"]):r for r in rows}
        self.assertEqual(len(by_xy),15)
        self.assertEqual(by_xy[330015,3919985]["分层"],"边界带")
        self.assertEqual(by_xy[330015,3919985]["层像元数"],11)
        self.assertEqual(by_xy[330045,3919955]["判定类别"],0)
        self.assertEqual(by_xy[330075,3919895]["分层"],"水体内部")
        self.assertEqual(by_xy[330075,3919895]["层像元数"],4)
        self.assertNotIn((330075,3919925),by_xy)

    def test_stratified_repeatable_blind(self):
        mask = np.zeros((60,60))
        mask[:,30:] = 1
        a = frame(mask)
        rows = validation.samples(a)
        self.assertEqual(rows,validation.samples(a))
        self.assertEqual(len(rows),150)
        self.assertEqual(len({(r["X"],r["Y"]) for r in rows}),150)
        self.assertEqual(len({r["样点编号"] for r in rows+validation.samples(frame(mask,2024))}),300)
        self.assertEqual({p["分层"]:p["层像元数"] for p in rows},
                         {"水体内部":1740,"边界带":120,"非水内部":1740})
        for group in ("水体内部","边界带","非水内部"):
            self.assertEqual(sum(r["分层"]==group for r in rows),50)
        blind = validation.blind(rows)
        self.assertEqual(blind,validation.blind(rows))
        self.assertNotEqual([r["样点编号"] for r in rows],[r["样点编号"] for r in blind])
        for r in blind:
            self.assertEqual(list(r),["样点编号","日期","影像ID","坐标系","X","Y","参考类别"])
            self.assertEqual(r["参考类别"],"")

    def test_area_weighted_estimate(self):
        # 水内、边界、非水分别占 3/10、2/10、5/10，每层只抽 2 个像元。
        points = validation.samples(frame([[1,1,1,1,0,0,0,0,0,0]]),size=2)
        refs = labeled(points)
        edge = {p["样点编号"] for p in points if p["分层"]=="边界带"}
        for r in refs:
            if r["样点编号"] in edge:
                r["参考类别"] = 1-r["参考类别"]
        result, = validation.score(points, refs)
        self.assertEqual((result["样点数"],result["有效像元数"]),(6,10))
        for key, expected in (("真水体_TP_pct",30),("误判水体_FP_pct",10),("漏判水体_FN_pct",10),
                              ("真非水_TN_pct",50),("水体精确率_pct",75),("水体召回率_pct",75),
                              ("水体IoU_pct",60),("水体F1_pct",75),("总体精度_pct",80)):
            self.assertAlmostEqual(result[key],expected)

    def test_one_or_two_complete_dates_and_zero_denominator(self):
        empty = validation.samples(frame([[0,0]]))
        full = validation.samples(frame([[1,1,1]],2024))
        points = full+empty
        refs = labeled(empty)
        one, = validation.score(points, refs+validation.blind(full))
        self.assertEqual(one["总体精度_pct"],100)
        for k in ("水体精确率_pct","水体召回率_pct","水体IoU_pct","水体F1_pct"):
            self.assertIsNone(one[k])
        self.assertEqual([one],validation.score(points,refs))
        for ref in refs:
            ref["参考类别"] = 1
        both = validation.score(points,labeled(full)+refs)
        self.assertEqual([p["日期"] for p in both],["2023-05-10","2024-05-10"])
        self.assertIsNone(both[0]["水体精确率_pct"])
        self.assertEqual(both[0]["水体召回率_pct"],0)
        self.assertEqual(both[0]["水体F1_pct"],0)
        self.assertEqual(both[1]["水体F1_pct"],100)

    def test_csv_and_excel(self):
        import openpyxl
        points = validation.samples(frame([[1,0,1],[0,255,1]]))
        refs = labeled(points)
        text = StringIO()
        writer = csv.DictWriter(text,fieldnames=list(refs[0]))
        writer.writeheader()
        writer.writerows(refs)
        book = openpyxl.Workbook()
        book.active.append(list(refs[0]))
        for row in refs:
            book.active.append(list(row.values()))
        buf = BytesIO()
        book.save(buf)
        for raw,name in ((text.getvalue().encode("utf-8-sig"),"test.csv"),(buf.getvalue(),"test.xlsx")):
            self.assertEqual(validation.score(points,app.table(raw,name))[0]["水体IoU_pct"],100)

    def test_reject_bad_refs_and_empty_input(self):
        points = validation.samples(frame([[1,1,0],[0,1,0]]))
        refs = labeled(points)
        for bad in ([],refs[:-1],refs+[refs[0]],validation.blind(points)):
            with self.assertRaises(ValueError):
                validation.score(points,bad)
        for k,v in (("日期","2025-05-10"),("样点编号","无"),("影像ID","换景"),("坐标系","EPSG:4326"),
                    ("X",refs[0]["X"]+.1),("Y","NaN"),("X",""),("参考类别",True),("参考类别",2),("参考类别",""),
                    ("参考类别","水体")):
            with self.subTest(key=k,value=v),self.assertRaises(ValueError):
                validation.score(points,[dict(refs[0],**{k:v})]+refs[1:])
        with self.assertRaises(ValueError):
            validation.samples(frame([[255,255]]))

    def test_interval_with_sampling_fraction(self):
        # 水体层 N=10 抽 5，两个样点误判。其余层全查且正确。
        points = validation.samples(frame([[1]*11+[0]*5]),size=5)
        refs = labeled(points)
        by_id = {r["样点编号"]:r for r in refs}
        for p in points[:2]:
            by_id[p["样点编号"]]["参考类别"]=0
        row,=validation.score(points,refs)
        self.assertEqual(row["总体精度_pct"],75)
        # 总体正确个数的估计方差 = 10² (1−5/10) × 0.30/5 = 3。
        self.assertAlmostEqual(row["总体精度_下限95_pct"],75-100*1.96*math.sqrt(3)/16,places=4)
        self.assertAlmostEqual(row["总体精度_上限95_pct"],75+100*1.96*math.sqrt(3)/16,places=4)
        self.assertAlmostEqual(row["水体精确率_下限95_pct"],100*(7-1.96*math.sqrt(3))/11,places=4)
        self.assertEqual(row["水体IoU_上限95_pct"],row["水体精确率_上限95_pct"])
        self.assertIsNone(row["水体召回率_上限95_pct"])
        self.assertIn("水体召回率",row["区间说明"])
        self.assertLess(row["水体F1_下限95_pct"],row["水体F1_pct"])

    def test_intervals_not_estimable(self):
        for n,word in ((1,"不足"),(3,"方差"),(50,"全查")):
            points=validation.samples(frame([[1]*10+[0]*10]),size=n)
            row,=validation.score(points,labeled(points))
            self.assertIsNone(row["总体精度_下限95_pct"])
            self.assertIn(word,row["区间说明"])
        empty=validation.samples(frame([[0]*20]))
        row,=validation.score(empty,labeled(empty))
        self.assertIsNone(row["水体IoU_上限95_pct"])
        self.assertIn("分母",row["区间说明"])


class PositionValidationTests(unittest.TestCase):
    def setUp(self):
        self.a,self.b=frame([[1]]),frame([[1]],2024)
        # 3:4:5 斜测线，起点在左侧，左岸距离较小，迁移向左为正。
        row={"断面编号":"F001","起点X":330000,"起点Y":3920000,"终点X":330060,"终点Y":3919920,
             "前期左岸X":330012,"前期左岸Y":3919984,"前期右岸X":330048,"前期右岸Y":3919936,
             "后期左岸X":330006,"后期左岸Y":3919992,"后期右岸X":330045,"后期右岸Y":3919940,
             "左岸位移_m":10,"右岸位移_m":5,"质量标记":"完整覆盖"}
        self.rows=[row]
        self.refs=validation.position_template(self.rows,self.a,self.b)

    def score(self,refs):
        return validation.position_score(self.rows,self.a,self.b,refs)

    def test_blind_ordinal_and_signed_migration(self):
        self.assertEqual(len(self.refs),2)
        self.assertEqual(self.refs[0]["测线长度_m"],100)
        self.assertNotIn("前期左岸X",self.refs[0])
        self.assertNotIn("左岸位移_m",self.refs[0])
        self.assertEqual(self.refs[0]["左岸参考距离_m"],"")
        self.refs[0].update(左岸参考距离_m="25",右岸参考距离_m=85)
        self.refs[1].update(左岸参考距离_m=15,右岸参考距离_m=70)
        result=self.score(self.refs[::-1])
        self.assertEqual(len(result["details"]),8)
        self.assertEqual([v["误差_m"] for v in result["details"]],[-5,-5,0,-5,5,10,0,-10])
        self.assertEqual(result["summary"][-1]["Bias_m"],-10)
        self.assertEqual(result["summary"][-1]["MAE_m"],10)
        self.assertEqual(result["summary"][-1]["RMSE_m"],10)
        self.assertEqual(result["summary"][-1]["样本数"],1)

    def test_reversed_line_partial_reference_and_unavailable_predictions(self):
        self.rows.append(dict(self.rows[0],断面编号="F002",起点X=330060,起点Y=3919920,
                              终点X=330000,终点Y=3920000,质量标记="多段水体，需复核"))
        self.rows.append(dict(self.rows[0],断面编号="F003",前期左岸X=None,后期左岸Y=None))
        refs=validation.position_template(self.rows,self.a,self.b)
        self.assertEqual(len(refs),4)
        for r in refs:
            if r["日期"]==self.a["date"]:
                l,rgt=(25,85) if r["断面编号"]=="F001" else (77,15)
                r.update(左岸参考距离_m=l,右岸参考距离_m=rgt)
        result=self.score(refs)
        self.assertEqual(len(result["summary"]),3)
        self.assertEqual(result["summary"][0]["样本数"],2)
        self.assertEqual(result["summary"][0]["Bias_m"],-1)
        self.assertEqual(result["summary"][0]["MAE_m"],4)
        self.assertAlmostEqual(result["summary"][0]["RMSE_m"],math.sqrt(17),places=3)
        self.assertEqual(len(self.score([refs[0]])["details"]),3)

    def test_reject_incomplete_or_mismatched_positions(self):
        x=dict(self.refs[0],左岸参考距离_m=20,右岸参考距离_m=80)
        for bad in ([],self.refs,[x,x],[{}]):
            with self.assertRaises(ValueError):
                self.score(bad)
        for k,v in (("日期","2025-01-01"),("影像ID","x"),("坐标系","x"),("断面编号","F004"),
                    ("起点X",0),("终点Y",0),("测线长度_m",500),("左岸参考距离_m","NaN"),
                    ("左岸参考距离_m",-1),("左岸参考距离_m",90),("右岸参考距离_m",20),
                    ("右岸参考距离_m",""),("左岸参考距离_m",True),("右岸参考距离_m",101)):
            with self.subTest(k=k,v=v),self.assertRaises(ValueError):
                self.score([dict(x,**{k:v})])

    def test_source_migration_and_orientation(self):
        self.rows[0].update(起点X=330060,起点Y=3919920,终点X=330000,终点Y=3920000)
        refs=validation.position_template(self.rows,self.a,self.b)
        refs[0].update(左岸参考距离_m=75,右岸参考距离_m=15)
        refs[1].update(左岸参考距离_m=85,右岸参考距离_m=30)
        result=self.score(refs)
        self.assertEqual([r["误差_m"] for r in result["details"][-2:]],[0,-10])
        self.rows[0]["右岸位移_m"]=-5
        with self.assertRaisesRegex(ValueError,"迁移量不一致"):
            self.score(refs)
