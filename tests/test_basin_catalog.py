"""站点分类、资料状态和项目隔离。"""
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app


class StationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        app.init(self.home/'lab.sqlite')
        self.db = app.database(self.home/'lab.sqlite')
        self.addCleanup(self.db.close)
        self.db.execute("insert into projects values(2,'第二项目')")

    def run_op(self, op, pid=1, files=None, **options):
        return app.process(self.db, dict(op=op,pid=pid,**options),files or {})

    def test_roles_are_not_inferred_from_river_or_name(self):
        import basin
        sites = [
            dict(name='苏泗庄',river='黄河',province='山东',type='river'),
            dict(name='苏泗庄',river='另一河',province='山东',type='river'),
            dict(name='小浪底水库',river='黄河',province='河南',type='rsvr'),
            dict(name='小浪底',river='黄河',province='河南',type='river'),
            dict(name='小浪底',river='黄河',province='另一省',type='river'),
            dict(name='临潼',river='渭河',province='陕西',type='river'),
        ]
        records = basin.describe(sites,self.home)
        self.assertEqual([r['role'] for r in records],['level','unknown','rsvr','hydro','unknown','hydro'])
        self.assertFalse(records[2]['sediment'])
        self.assertTrue(records[3]['sediment'])
        self.assertFalse(records[1]['files'])
        self.assertFalse(records[4]['files'])
        self.assertTrue(records[5]['sediment'])

    def test_history_counts_nonempty_values_per_variable(self):
        import basin
        p = basin._path(self.home,'history','花园口')
        p.parent.mkdir(parents=True)
        p.write_text('站名,日期,流量原值,水位原值\n花园口,1947-05-01,,7\n花园口,1948-05-02,0,8\n',encoding='utf-8')
        item = next(f for f in basin._files(self.home,'花园口','hydro') if f['id']=='history')
        self.assertIn('流量 1',item['period'])
        self.assertIn('水位 2',item['period'])
        self.assertIn('含沙量 0',item['period'])

    def test_portable_public_index_and_missing_archive(self):
        import basin
        data = basin.catalog(self.home,self.home)
        self.assertFalse(data['local'])
        sites = data['sites']
        self.assertGreater(len(sites),7)
        self.assertEqual(len({(s['name'],s['river'],s['province']) for s in sites}),len(sites))
        target = next(s for s in sites if s['name']=='花园口')
        self.assertEqual(target['role'],'hydro')
        self.assertTrue(target['sediment'])
        self.assertTrue(any(f['id']=='wen' and f['local'] for f in target['files']))
        self.assertFalse(any(f['local'] for f in target['files'] if f['id']!='wen'))
        self.assertFalse(any(f['local'] for s in sites if s['name']=='孙口' for f in s['files']))

    def test_legacy_paper_location_keeps_its_citation(self):
        import basin
        station = dict(name='三湖河口',river='黄河',province='内蒙古',type='paper',lon=108.46,lat=40.37)
        paper,river = basin.describe([station,dict(station,type='river')],self.home)
        self.assertEqual(paper.get('ref'),'bai')
        self.assertFalse(river.get('ref'))

    def test_station_file_is_limited_to_catalog(self):
        import basin
        data = basin.station_csv(self.home, 'wen','高村')
        self.assertEqual(len(app.table(data,'年表.csv')),73)
        self.assertNotIn('利津',data.decode('utf-8-sig'))
        for key, site in [('../../app.py','高村'),('wen','孙口'),('annual','花园口')]:
            with self.assertRaises(ValueError):
                basin.station_csv(self.home,key,site)

    def test_line_layers_are_isolated_by_project(self):
        body='断面编号,起点X,起点Y,终点X,终点Y\nS1,115.1,35.1,115.3,35.2'.encode()
        def send(kind,evidence='',pid=1):
            file=SimpleNamespace(filename='field.csv',file=io.BytesIO(body))
            return self.run_op('basin_upload',pid,{'a':file},kind=kind,crs='4326',evidence=evidence)
        self.assertEqual(self.run_op('basin_layers'),{})
        with self.assertRaises(ValueError):
            send('measured')
        send('measured','独立测试资料')
        send('virtual')
        self.assertEqual(set(self.run_op('basin_layers')),{'measured','virtual'})
        self.assertEqual(self.run_op('basin_layers',2),{})
        self.run_op('basin_clear',kind='measured',pid=2)
        self.assertEqual(self.run_op('basin_layers')['measured']['lines'][0]['id'],'S1')
        self.run_op('basin_clear',kind='measured')
        self.assertEqual(set(self.run_op('basin_layers')),{'virtual'})

    def test_only_access_own_project_analyses(self):
        item=dict(meta={'op':'migration'},first={'crs':'EPSG:32650'},last={'crs':'EPSG:32650'},
                  rows=[dict(断面编号='F01',起点X=330000,起点Y=3920000,终点X=330100,终点Y=3920200)])
        import gzip
        self.db.execute("insert into analyses values (5,1,'记录','migration','2024',?)",(gzip.compress(app.dumps(item)),))
        self.assertEqual(self.run_op('basin_record',id=5)['lines'][0]['id'],'F01')
        with self.assertRaises(ValueError):
            self.run_op('basin_record',pid=2,id=5)
