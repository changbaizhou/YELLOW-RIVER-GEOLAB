"""黄河地貌实验室。单用户本地 HTTP 服务，入口仅绑定回环地址。"""
import sys, os, argparse, base64, csv, io, json, secrets, sqlite3, threading, time, webbrowser, zipfile, gzip
from datetime import date, datetime
from pathlib import Path
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from hashlib import sha256
import warnings
with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import cgi  # 随程序固定分发 Python 3.12

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import hub
SAMPLES = ROOT/'samples'
EDS = ROOT.parent/'Eds_YellowRiver_1966-2014'/'Eds_YellowRiver_1966-2014.xlsx'
TOKEN = secrets.token_hex(32)
MB = 1024 * 1024
clock = time.monotonic()
VERSION = "1.6.0"
series_jobs = {}
series_lock = threading.Lock()

def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',',':')).encode()

def b64(data):
    return base64.b64encode(data).decode('ascii')

def fname(s):
    return Path(str(s)).name[:180]

def check_office(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.filelist) > 3000 or sum(i.file_size for i in z.filelist) > 200*MB:
            raise ValueError('文件展开后过大，请另存精简版。')

def table(data, name):
    def convert(v):
        if isinstance(v, datetime): return v.date().isoformat()
        if isinstance(v, date): return v.isoformat()
        return v if v is not None else ''
    def parse(it):
        head = [str(convert(c)).strip() for c in next(it, ())]
        while head and not head[-1]: head.pop()
        if not head or len(head) > 200 or '' in head or len(set(head)) != len(head):
            raise ValueError('首行应为唯一的非空列名，请核对表头。')
        rows = []
        for vs in it:
            if not any(v is not None and str(v).strip() for v in vs): continue
            if any(v not in (None,'') for v in vs[len(head):]):
                raise ValueError('数据列数超过表头，请核对分隔符。')
            rows.append({k:convert(vs[n]) if n<len(vs) else '' for n,k in enumerate(head)})
            if len(rows) > 250000: raise ValueError('请分批导入，每表不超过25万行。')
        if not rows: raise ValueError('表中没有记录。')
        return rows
    if name.lower().endswith('.xlsx'):
        import openpyxl
        check_office(data)
        wb=openpyxl.load_workbook(io.BytesIO(data),read_only=True,data_only=True,keep_links=False)
        try:
            if all(f'Tab.{i}' in wb.sheetnames for i in range(1,6)) and '水文站点位置' in str(wb['Tab.1']['A1'].value):
                raise ValueError('这是四站地貌单元冲淤表。请在“断面与冲淤 → 四站年表”读取，断面差分需要起点距与高程点列。')
            return parse(wb.worksheets[0].values)
        finally: wb.close()
    if not name.lower().endswith(('.csv','.tsv')): raise ValueError('请选择 CSV、TSV 或 XLSX 首表。')
    try: text=data.decode('utf-8-sig')
    except UnicodeDecodeError: text=data.decode('gb18030')
    return parse(csv.reader(io.StringIO(text,newline=''),delimiter='\t' if '\t' in text.split('\n',1)[0] else ','))

def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')

def database(path):
    db=sqlite3.connect(path,timeout=15)
    db.row_factory=sqlite3.Row
    return db

def init(path):
    with closing(database(path)) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, title TEXT NOT NULL UNIQUE);
        INSERT OR IGNORE INTO projects(id,title) VALUES(1,'花园口—利津');
        CREATE TABLE IF NOT EXISTS analyses(id INTEGER PRIMARY KEY, pid INTEGER, title TEXT, kind TEXT, stamp TEXT, content BLOB);
        CREATE TABLE IF NOT EXISTS basin_lines(pid INTEGER, kind TEXT, content BLOB, PRIMARY KEY(pid,kind));
        CREATE TABLE IF NOT EXISTS papers(id INTEGER PRIMARY KEY, pid INTEGER, title TEXT, pages INTEGER, digest TEXT, content BLOB, UNIQUE(pid,digest));
        CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY,pid INTEGER,sentence TEXT,reference TEXT,page INTEGER,quote TEXT,document TEXT,digest TEXT);
        CREATE TABLE IF NOT EXISTS scene_cache(query TEXT PRIMARY KEY, content BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS water_cache(query TEXT PRIMARY KEY, stamp TEXT, stats TEXT, png BLOB, tif BLOB);
        """)

def scene_search(db,pid,opts,offline):
    query=hub.scene_query(opts['start'],opts['end'],opts['bbox'],opts['sensor'],opts['limit'])
    key=json.dumps([pid,*query],default=str)
    reason=''
    if not offline:
        try:
            rows,info=hub.query_catalog(*query)
        except hub.CatalogUnavailable as exc:
            reason=str(exc)
        else:
            info['fetched']=now()
            db.execute('insert or replace into scene_cache values(?,?)',(key,dumps([rows,info])))
            db.execute('delete from scene_cache where rowid not in (select rowid from scene_cache order by rowid desc limit 100)')
            return rows,info
    saved=db.execute('select content from scene_cache where query=?',(key,)).fetchone()
    if not saved:
        hint='请检查网络或系统代理后重试。' if reason else '请先用同一条件联网检索。'
        raise ValueError(reason+'当前项目没有匹配的影像清单缓存。'+hint)
    rows,info=json.loads(saved[0])
    return rows,dict(info,mode='cache',reason=reason)

def catalog(db,pid):
    def query(sql, params=()): return [dict(r) for r in db.execute(sql,params)]
    return dict(pid=pid,projects=query('select * from projects order by id'),
        history=query('select id,title,stamp,kind from analyses where pid=? order by id desc',(pid,)),
        papers=query('select id,title,pages,digest from papers where pid=? order by id desc',(pid,)),
        cards=query('select * from cards where pid=? order by id',(pid,)),eds=EDS.is_file(),folder=str(HOME),version=VERSION)

def process(db,m,files):
    op=m['op']
    pid=int(m.get('pid',1))
    opts=m.get('opts',{})
    demo=opts.get('demo') is True
    meta={'op':op,'version':VERSION,'time':now(),'parameters':opts,'inputs':[]}
    def data(key, sample=None, limit=48):
        if sample:
            f=SAMPLES/sample
            if f.parent!=SAMPLES: raise ValueError('无效示例路径')
            name=f.name
            buf=f.read_bytes()
        else:
            if key not in files or not files[key].filename: raise ValueError('请先选择相应的输入文件。')
            name=fname(files[key].filename)
            buf=files[key].file.read(limit*MB+1)
            if not buf or len(buf)>limit*MB: raise ValueError(f'{name} 为空或超过 {limit} MiB，请检查文件。')
        meta['inputs'].append({'key':key,'name':name,'sha256':sha256(buf).hexdigest()})
        return buf,name
    def rows(key='a',sample=None): return table(*data(key,sample))
    if op=='preview':
        from preview import preview
        return preview(str(m.get('sid','')))
    if op=='new':
        name=m['name'].strip()
        if not 1<=len(name)<=60: raise ValueError('请填写1至60字项目名。')
        try: pid=db.execute('insert into projects(title) values(?)',(name,)).lastrowid
        except sqlite3.IntegrityError: raise ValueError('项目名已存在。')
    if not db.execute('select 1 from projects where id=?',(pid,)).fetchone():
        raise ValueError('请刷新并重新选择项目。')
    if op=='basin_catalog':
        import basin
        return basin.catalog(HOME,basin.archive())
    if op=='basin_csv':
        import basin
        return {'csv':b64(basin.station_csv(basin.archive(),m['key'],m['station']))}
    if op=='basin_record':
        import basin_lines
        row=db.execute("select title,content from analyses where id=? and pid=? and kind in ('series','migration')",
                       (int(m['id']),pid)).fetchone()
        if not row:raise ValueError('本项目未找到这条测线记录。')
        result=json.loads(gzip.decompress(row['content']))
        return {'source':row['title'],'lines':basin_lines.project_lines(result)}
    if op in ('basin_upload','basin_layers','basin_clear'):
        if op!='basin_layers':
            kind=m.get('kind')
            if kind not in ('measured','virtual'):raise ValueError('请选择测线类型。')
            if op=='basin_clear':
                db.execute('delete from basin_lines where pid=? and kind=?',(pid,kind))
            else:
                import basin_lines
                buf,name=data('a',limit=12)
                evidence=str(m.get('evidence','')).strip()
                if len(evidence)>500:raise ValueError('测线来源最多 500 字。')
                records=None if name.lower().endswith(('.json','.geojson')) else table(buf,name)
                lines=basin_lines.import_lines(buf,name,records,m.get('crs'),kind,evidence)
                item=dict(source=evidence or name,filename=name,sha256=sha256(buf).hexdigest(),lines=lines)
                db.execute('insert or replace into basin_lines(pid,kind,content) values(?,?,?)',(pid,kind,dumps(item)))
        return {kind:json.loads(buf) for kind,buf in db.execute('select kind,content from basin_lines where pid=?',(pid,))}
    if op=='save':
        title=m['name'].strip()[:120]
        if not title: raise ValueError('请填写结果名称。')
        item=m['result']
        db.execute('insert into analyses(pid,title,kind,stamp,content) values(?,?,?,?,?)',
                   (pid,title,item['meta']['op'],now(),gzip.compress(dumps(item),3)))
    if op in ('remove','forget','discard'):
        target={'remove':'analyses','forget':'papers','discard':'cards'}[op]
        db.execute(f'delete from {target} where id=? and pid=?',(int(m['id']),pid))
    if op=='card':
        c=m['card']
        sentence,reference=c['sentence'].strip(),c['reference'].strip()
        if not sentence or not reference or max(len(sentence),len(reference))>1500:
            raise ValueError('请填写完整摘记与题录，每项最多1500字。')
        db.execute('insert into cards(pid,sentence,reference,page,quote,document,digest) values(?,?,?,?,?,?,?)',
            (pid,sentence,reference,int(c['page']),c['quote'],c['document'],c['digest']))
    if op=='notebook':
        import notebook
        return dict(docx=b64(notebook.create(m['title'],catalog(db,pid)['cards'])))
    if op in ('models','draft'):
        import assistant_local
        if op=='models':return {'models':assistant_local.models()}
        return {'text':assistant_local.draft(m['model'],m['quote'])}
    if op in ('info','new','save','remove','forget','card','discard'): return catalog(db,pid)
    if op=='read':
        rec=db.execute('select content from analyses where id=? and pid=?',(int(m['id']),pid)).fetchone()
        if not rec: raise ValueError('记录已移除，请刷新。')
        return json.loads(gzip.decompress(rec['content']))
    if op=='migration_zip':
        import migration_export
        return {'zip':b64(migration_export.pack(m['result']))}
    if op=='basemap':
        import basemap
        return basemap.fetch(m['sid'],m['bbox'],m['crs'],m['affine'],m['width'],m['height'])
    if op=='water_samples':
        import migration
        return {'samples':migration.blind_samples(m['masks'])}
    if op=='position_template':
        import water_validation
        return {'samples':water_validation.position_template(m['rows'],m['first'],m['last'])}
    if op in ('migration_score','position_score'):
        evidence=str(m.get('evidence','')).strip()
        if not 1<=len(evidence)<=500:raise ValueError('请填写参考资料与日期，最多 500 字。')
        refs=table(*data('ref',limit=4))
        if op=='position_score':
            import water_validation
            scores=water_validation.position_score(m['rows'],m['first'],m['last'],refs)
        else:
            import migration
            scores={'rows':migration.score(m['masks'],refs)}
        return {'validation':dict(scores,evidence=evidence,file=meta['inputs'][0])}
    if op in ('migration_source','migration'):
        import migration
        source=m.get('id') if op=='migration_source' else opts.get('source')
        if source=='current' and op=='migration':
            series=m.get('series',{})
        else:
            rec=db.execute("select content from analyses where id=? and pid=? and kind='series'",(source,pid)).fetchone()
            if not rec:raise ValueError('请在当前项目选择已保存的多年河宽记录。')
            series=json.loads(gzip.decompress(rec['content']))
        if op=='migration_source':return migration.source_info(series)
        return dict(migration.analyze(series,opts,meta),meta=meta)
    if op in ('series_status','series_stop'):
        with series_lock:
            job=series_jobs.get((pid,m.get('job')))
            if not job:return {'running':False}
            if op=='series_stop':job['stop'].set()
            return dict(running=True,**job['progress'])
    if op=='series_zip':
        import series_export
        return {'zip':b64(series_export.pack(m['result']))}
    if op=='series':
        import river_series
        key=(pid,str(m.get('job','')))
        job=dict(stop=threading.Event(),progress=dict(message='正在检查参数',done=0,total=1))
        with series_lock:
            if series_jobs:raise ValueError('已有多年分析正在运行，请先等待或停止。')
            series_jobs[key]=job
        def report(message,done,total):
            job['progress']=dict(message=message,done=done,total=total)
        try:
            daily=rows('a') if 'a' in files else None
            result=river_series.run(db,pid,opts,lambda q:scene_search(db,pid,q,False),daily,now,report,job['stop'].is_set)
            meta['source']='逐年目录和原始波段，逐景来源见清单' if not opts.get('only') else '逐年影像目录'
            meta['finished']=now()
            meta['demo']=result['demo']
            meta['stopped']=result['stopped']
        finally:
            with series_lock:series_jobs.pop(key,None)
    elif op=='plane':
        import geo
        if demo:
            start,end=int(opts['start']),int(opts['end'])
            if not 2000<=start<end<=2025: raise ValueError('请选择2000—2025年间先后两个年份。')
            with zipfile.ZipFile(SAMPLES/'gaocun.zip') as z:
                a,b=[z.read(f'RivGraph/Gaocun-Sunkou/{y}/Gaocun-Sunkou_{y}_active_channel_cleaned.tif') for y in [start,end]]
            opts.update(mode='mask',window=[675,2255,390,172])
            meta['source']='Song, Xu & Bai • 10.5281/zenodo.21211950 • CC BY 4.0'
        else: a,b=[data(k,limit=256)[0] for k in ['a','b']]
        result,png,tif=geo.analyze(a,b,opts)
        result.update(png=b64(png),tif=b64(tif))
        if demo:
            result['annual']=table((ROOT/'web'/'year.csv').read_bytes(),'year.csv')
            if {start,end}&{2003,2006,2012}:
                result['notes'].insert(0,'本次包含面积异常年份。请对照原始影像、非目标水体、掩膜和同期水情。')
        if opts.get('lines'):
            import transects
            result['lines']=transects.measure(tif,rows('l','lines.csv' if demo else None),{})
    elif op=='batch':
        import batch
        raw=data('a','gaocun.zip' if demo else None,256)[0]
        if demo:
            opts['window']=[675,2255,390,172]
            meta['source']='Song, Xu & Bai • 10.5281/zenodo.21211950 • CC BY 4.0'
        result=batch.analyze(raw,rows('l','lines.csv' if demo else None) if demo or 'l' in files else [],opts)
    elif op=='explore':
        import explore,eds
        if 'a' in files:buf=data('a')[0]
        elif EDS.is_file():
            buf=EDS.read_bytes()
            meta['inputs'].append(dict(name=EDS.name,sha256=sha256(buf).hexdigest()))
        else: raise ValueError('请上传原版四站工作簿。')
        opts['lag']=int(opts['lag'])
        meta['source']='10.3974/geodb.2022.06.06.V1'
        if 'b' not in files:meta['source']+=' / Wen Yihao • 10.5281/zenodo.15045090 • CC BY 4.0'
        result=explore.pair(eds.read(buf)['rows'],rows('b',None if 'b' in files else 'annual.csv'),opts)
    elif op=='annual':
        result={'rows':rows('a','annual.csv' if demo else None)}
        keys=['站名','年份','年径流量(亿m³)','年输沙量(亿t)']
        if demo: meta['source']='Wen Yihao • 10.5281/zenodo.15045090 • CC BY 4.0'
        seen=set()
        for r in result['rows']:
            if any(k not in r for k in keys): raise ValueError('请与年表模板的四个表头及单位保持一致。')
            r['年份']=int(r['年份'])
            pair=(r['站名'],r['年份'])
            if pair in seen or not pair[0] or not 1800<=pair[1]<=2200:raise ValueError('请核对站名、年份及重复站年记录。')
            seen.add(pair)
            for k in keys[2:]:
                if r[k] in ('',None): r[k]=None
                else:
                    r[k]=float(r[k])
                    if not 0<=r[k]<1e7:raise ValueError('年水沙数值异常，请核对单位与缺测码。')
    elif op=='daily':
        daily=rows('a','daily.csv' if demo else None)
        result={'rows':hub.annual(daily),'demo':demo or any('模拟' in str(x.get('来源','')) for x in daily)}
    elif op=='search':
        scenes,meta['retrieval']=scene_search(db,pid,opts,m.get('offline') is True)
        result={'rows':scenes}
    elif op=='water':
        import water
        result,png,tif=water.extract(str(opts['sid']).strip(),opts['bbox'],opts['threshold'])
        meta['source']=result['provider']
        result.update(png=b64(png),tif=b64(tif))
    elif op=='match':
        scenes=m.get('scenes') if opts.get('online') else rows('b','scenes.csv' if demo else None)
        if opts.get('online'): meta['catalog']=m.get('catalog')
        daily=rows('a','daily.csv' if demo else None)
        result={'rows':hub.match_scenes(scenes,daily,opts['min'],opts['max'],opts['cloud'],opts['station']),
                'demo':demo or any('模拟' in str(x.get('来源','')) for x in daily)}
        if result['demo']:
            for row in result['rows']:row['水文来源']='含模拟数据'
    elif op=='sections':
        import sections
        result=sections.analyze(rows('a','xs.csv' if demo else None),opts)
        if 'b' in files:
            import interval
            result['interval']=interval.totals(rows('b'),opts['before'],opts['after'],opts['station'])
            if result['demo'] != result['interval']['demo']:
                raise ValueError('请分别处理模拟与实测资料，核对断面及逐日水沙的来源列。')
    elif op=='eds':
        import eds
        if opts.get('local'):
            if not EDS.is_file():raise ValueError('请选择原版工作簿。')
            buf=EDS.read_bytes()
            meta['inputs'].append({'name':EDS.name,'sha256':sha256(buf).hexdigest()})
        else:buf=data('a')[0]
        check_office(buf)
        result=eds.read(buf)
        meta['source']='10.3974/geodb.2022.06.06.V1'
    elif op=='digit':
        import digitize
        result,png=digitize.trace(data('a','diagram.png' if demo else None,24)[0],opts)
        result['png']=b64(png)
    elif op=='build':
        import assemble
        result=assemble.build(*(rows(k,s if demo else None) for k,s in zip('abc',ASSEMBLY)),opts)
    elif op=='model':
        import sections
        if m.get('dataset'):
            source=m['dataset']
            meta['assembled']=source['meta']
            result=sections.model(source['rows'],opts)
        else: result=sections.model(rows('a','model.csv' if demo else None),opts)
    elif op=='papers':result={'rows':hub.search_papers(opts['query'],int(opts['limit']))}
    elif op=='importpdf':
        import evidence
        raw,title=data('a',limit=50)
        doc=evidence.extract(raw)
        digest=sha256(raw).hexdigest()
        cursor=db.execute('insert or ignore into papers(pid,title,pages,digest,content) values(?,?,?,?,?)',
                          (pid,title,doc['pages'],digest,gzip.compress(dumps(doc['text']),3)))
        return {**catalog(db,pid),'notes':doc['notes'] if cursor.rowcount else ['项目已有此文件，已沿用索引。']}
    elif op=='evidence':
        import evidence
        records=db.execute('select * from papers where pid=?',(pid,))
        docs=[]
        for r in records:
            meta['inputs'].append(dict(name=r['title'],sha256=r['digest']))
            docs.append(dict(title=r['digest'],text=json.loads(gzip.decompress(r['content']))))
        if not docs: raise ValueError('先导入一份有文字层的 PDF。')
        result={'rows':evidence.search(docs,opts['query'])}
        names={r['sha256']:r['name'] for r in meta['inputs']}
        for row in result['rows']:
            row['SHA256']=row['文献']
            row['文献']=names[row['SHA256']]
    elif op=='refs':
        import check_refs
        buf=data('a',limit=64)[0]
        check_office(buf)
        found,n=check_refs.rows_from_doc(io.BytesIO(buf))
        keys=['段序','字符位置','域显示片段','目标书签','文献段序','结构检查','对应原句','文末目标段']
        result={'rows':[dict(zip(keys,r)) for r in found],'total':n}
    else: raise ValueError('该功能不可用。')
    return dict(result,meta=meta)

ASSEMBLY=('assemble_xs.csv','assemble_annual.csv','assemble_widths.csv')
TYPES={'.html':'text/html; charset=utf-8','.css':'text/css; charset=utf-8','.js':'text/javascript; charset=utf-8',
       '.jpg':'image/jpeg','.json':'application/json; charset=utf-8',
       '.csv':'text/csv; charset=utf-8','.png':'image/png','.zip':'application/zip','.md':'text/plain; charset=utf-8'}
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def respond(self,data,kind='application/json; charset=utf-8',status=200):
        self.send_response(status)
        self.send_header('Content-Type',kind)
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def allowed(self):
        return self.headers.get('Host')==self.server.local and self.headers.get('Origin',self.server.url)==self.server.url
    def do_GET(self):
        if not self.allowed(): return self.respond(b'{}',status=403)
        uri=urlsplit(self.path).path
        if uri=='/':
            return self.respond((ROOT/'web/index.html').read_bytes().replace(b'@TOKEN@',TOKEN.encode()),TYPES['.html'])
        if uri in ('/app.css','/quality.css','/quality.js','/app.js','/series.js','/migration.js','/migration_map.js','/echarts.min.js','/year.csv'): f=ROOT/'web'/uri[1:]
        elif uri in ('/leaflet.css','/leaflet.js','/basin.js','/basin.css','/basin.json','/basin-relief.jpg','/lower-relief.jpg'):f=ROOT/'web'/uri[1:]
        elif uri in ('/gee_template.js','/README.md'):f=ROOT/uri[1:]
        elif uri.startswith('/samples/') and fname(uri[9:])==uri[9:]:f=SAMPLES/uri[9:]
        else:return self.respond(b'{}',status=404)
        if not f.is_file() or f.suffix not in TYPES:return self.respond(b'{}',status=404)
        self.respond(f.read_bytes(),TYPES[f.suffix])
    def do_POST(self):
        global clock
        if not self.allowed() or self.path!='/api' or self.headers.get('X-Lab-Token')!=TOKEN:
            return self.respond(b'{}',status=403)
        clock=time.monotonic()
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<530*MB:raise ValueError('总请求过大，请分批上传。')
            if self.headers.get_content_type()=='application/json':
                files={}
                m=json.loads(self.rfile.read(size))
            else:
                form=cgi.FieldStorage(fp=self.rfile,headers=self.headers,environ={'REQUEST_METHOD':'POST','QUERY_STRING':'','CONTENT_LENGTH':str(size),'CONTENT_TYPE':self.headers['Content-Type']},limit=size,max_num_fields=10)
                m=json.loads(form.getfirst('m'))
                files={k:form[k] for k in form.keys() if k!='m'}
            if m['op'] in ('alive','stop'):
                self.respond(b'{}')
                if m['op']=='stop': threading.Thread(target=self.server.shutdown,daemon=True).start()
                return
            with closing(database(HOME/'lab.sqlite')) as db, db:
                result=dumps(process(db,m,files))
            self.respond(result)
        except (ConnectionError,BrokenPipeError):pass
        except Exception as e:
            import traceback
            with (HOME/'diagnostic.log').open('a',encoding='utf8') as log:
                print(now(),file=log)
                traceback.print_exc(file=log)
            msg=str(e) if isinstance(e,(ValueError,RuntimeError)) else '处理失败。请核对文件、列名、单位及日期，详情见项目目录 diagnostic.log。'
            if isinstance(e,zipfile.BadZipFile):msg='无法打开工作簿或文稿，请选择未加密的原版 XLSX 或 DOCX。'
            self.respond(dumps({'error':msg[:500]}),status=400)

def serve():
    global HOME
    parser=argparse.ArgumentParser()
    parser.add_argument('--home',type=Path,default=ROOT/'data')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--port',type=int,default=0)
    args=parser.parse_args()
    HOME=args.home.resolve()
    HOME.mkdir(exist_ok=True,parents=True)
    init(HOME/'lab.sqlite')
    portfile=HOME/'address.txt'
    if not args.no_browser and portfile.exists():
        import urllib.request
        try:
            url=portfile.read_text().strip()
            if url.startswith('http://127.0.0.1:') and url[17:].isdigit():
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url,timeout=1) as r:
                    if b'YRGL-workspace' in r.read(1000):
                        webbrowser.open(url)
                        return
        except Exception: pass
    with ThreadingHTTPServer(('127.0.0.1',args.port),Handler) as srv:
        srv.local='127.0.0.1:'+str(srv.server_port)
        srv.url='http://'+srv.local
        portfile.write_text(srv.url)
        if not args.no_browser:
            webbrowser.open(srv.url)
        def expire():
            while time.monotonic()-clock<3600: time.sleep(60)
            srv.shutdown()
        threading.Thread(target=expire,daemon=True).start()
        try: srv.serve_forever()
        finally:
            if portfile.exists() and portfile.read_text()==srv.url:portfile.unlink()
if __name__=='__main__': serve()
