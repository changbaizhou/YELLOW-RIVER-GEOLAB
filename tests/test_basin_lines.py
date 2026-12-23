"""流域图测线导入、投影及来源隔离。"""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from basin_lines import import_lines, project_lines
from rasterio.warp import transform


def row(name="S01", **other):
    return dict(断面编号=name, 起点X=330000, 起点Y=3920000, 终点X=330100, 终点Y=3920200, **other)


def upload(rows, kind="virtual", crs="EPSG:32650", evidence=""):
    return import_lines(b"", "lines.csv", rows, crs, kind, evidence)


def feature(props, coords=None):
    return dict(type="Feature", properties=props, geometry=dict(
        type="LineString", coordinates=[[115,35],[115,35.1]] if coords is None else coords))


def geojson(features, kind="virtual", **options):
    data = json.dumps(dict(type="FeatureCollection",features=features,**options)).encode()
    return import_lines(data, "lines.geojson", None, "", kind, "外业记录")


class BasinLinesTests(unittest.TestCase):
    def test_measured_utm(self):
        line, = upload([row()], "measured", evidence="外业记录")
        self.assertEqual(line["id"], "S01")
        xs,ys = transform(4326,32650,*zip(*line["coords"]))
        for actual,expected in zip([*xs,*ys], [330000,330100,3920000,3920200]):
            self.assertAlmostEqual(actual,expected,delta=.001)

    def test_csv_and_cgcs2000(self):
        data = (ROOT/"samples/lines.csv").read_bytes()
        rows = app.table(data,"lines.csv")
        for crs in ("4326","EPSG:4490"):
            line = upload(rows,crs=crs)[0]
            self.assertEqual(line["coords"][0],[115.149,35.432])
        with self.assertRaisesRegex(ValueError,"示意"):
            upload(rows,"measured","4326","外业")

    def test_measured_evidence_and_kind(self):
        for kind, evidence in [("measured"," "), ("measured","模拟来源"), ("other","来源")]:
            with self.assertRaises(ValueError):
                upload([row()],kind,evidence=evidence)
        for attrs in ({"模拟标识":"含模拟数据"},{"水文来源":"模拟配流"},{"中心线位移_m":0},{"水面总交长_m":50},
                      {"左岸参考距离_m":"","右岸参考距离_m":"","影像ID":"scene"}):
            with self.assertRaises(ValueError):
                upload([row(**attrs)],"measured",evidence="外业")

    def test_geojson_line_ids_and_multiple_epochs(self):
        a = feature({"line_id":"F01","base_year":2020,"year":2020,"demo":0})
        b = feature(dict(a["properties"],year=2021))
        c = feature({"normal_id":"N01"})
        d = feature({"断面编号":"X","line_id":4}, [[115,35,9],[115,35.2,7],[115,35.4,8]])
        e = dict(feature(None),id=20)
        lines = geojson([a,b,c,d,e])
        self.assertEqual([x["id"] for x in lines], ["F01","N01","X","20"])
        self.assertEqual(lines[2]["coords"], [[115,35],[115,35.2],[115,35.4]])
        b["geometry"]["coordinates"][1][0] += .001
        with self.assertRaisesRegex(ValueError,"F01"):
            geojson([a,b])
        for item in (a,c,feature({"id":1,"demo":1}),feature({"line_id":"F01","center_m":0}),
                     feature({"id":1,"kind":"virtual"})):
            with self.assertRaises(ValueError):
                geojson([item],"measured")

    def test_projected_source_must_agree_with_table(self):
        with self.assertRaisesRegex(ValueError,"坐标系"):
            upload([row(坐标系="EPSG:32649")],crs="32650")
        with self.assertRaisesRegex(ValueError,"方向"):
            upload([row(),dict(row(),起点X=330100,终点X=330000,起点Y=3920200,终点Y=3920000)])

    def test_invalid_coordinates_and_structure(self):
        for field,value in (("起点X","NaN"),("终点Y",float("inf")),("起点Y",True),("起点X",1e8),
                            ("终点Y",None),("断面编号",""),("坐标系","EPSG:32649")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                upload([{**row(),field:value}])
        for rows in ([],[{}],[dict(row(),终点X=330000,终点Y=3920000)]):
            with self.assertRaises(ValueError):
                upload(rows)
        for crs in ("","3857","32750","32645","32652","EPSG:4326"):
            with self.assertRaises(ValueError):
                upload([row()],crs=crs)
        for coords in ([], [[115,35]], [[115,35],[115,35]], [[115,35],[115,29]],
                       [[35,115],[35.1,115]], [[115,35],None], [[115,35],["115",35.1]]):
            with self.assertRaises(ValueError):
                geojson([feature({"id":1},coords)])
        for invalid in (None, {}, feature({}), dict(feature({"id":2}),geometry={"type":"Polygon"}),
                        dict(feature({"id":1}),type="FeatureCollection")):
            with self.assertRaises(ValueError):
                geojson([invalid])
        with self.assertRaises(ValueError):
            geojson([feature({"id":1})],crs={"type":"name","properties":{"name":"EPSG:3857"}})
        with self.assertRaises(ValueError):
            import_lines(b"{","bad.geojson",None,"","virtual","")

    def test_unique_limits(self):
        self.assertEqual(len(upload([row()]*2001)),1)
        with self.assertRaises(ValueError):
            upload([row(str(i)) for i in range(2001)])
        with self.assertRaises(ValueError):
            geojson([feature({"id":"long"}, [[115,35],[115,35.1]]*25001)])

    def test_project_sources(self):
        frame = {"crs":"EPSG:32650"}
        series = dict(meta={"op":"series"},frames=[frame,frame],fixed=[row(年份=i) for i in (2018,2020)])
        migration = dict(meta={"op":"migration"},first=frame,last=frame,rows=[row()])
        before = deepcopy(series)
        self.assertEqual(project_lines(series),project_lines(migration))
        self.assertEqual(series,before)
        for bad in (dict(series,demo=True), dict(series,meta={"op":"series","demo":True}),
                    dict(series,frames=[]),dict(series,fixed=[row(水文来源="模拟配流")]),
                    dict(migration,last={"crs":"EPSG:32649"}),dict(migration,rows=[]),{}):
            with self.assertRaises(ValueError):
                project_lines(bad)
