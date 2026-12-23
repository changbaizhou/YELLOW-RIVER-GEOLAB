"""流域站点的分类依据与本机资料目录。只读取列明的资料表。"""
import csv
from functools import lru_cache
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCHIVE = '花园口至利津_七站公开数据'
EVIDENCE = json.loads((ROOT/'station_evidence.json').read_bytes())
RECORDS = {(s['name'], s['river'], s['province']):s for s in EVIDENCE['records']}
SEVEN = '花园口 夹河滩 高村 孙口 艾山 泺口 利津'.split()
ANNUAL = '花园口 高村 艾山 利津'.split()
PERIODS = '吉迈 玛曲 唐乃亥 贵德 小川 兰州 下河沿 石嘴山 三湖河口 头道拐 吴堡 龙门 潼关 三门峡 小浪底 花园口 利津'.split()
YEARLY = '唐乃亥 兰州 头道拐 潼关 花园口 利津'.split()
STORAGE = {'小浪底水库':'1999—2019','龙羊峡':'1986—2019','刘家峡水库':'1968—1990'}
CROSS = {'花园口','孙口','利津'}
YU = 'https://data.mendeley.com/datasets/grzcrfjvjr/1'
XU = 'https://data.mendeley.com/datasets/jg6mz5y3zx/1'
WEN = 'https://zenodo.org/records/15045090'
CAO = 'https://zenodo.org/records/17543579'
BULLETIN = 'http://www.yrcc.gov.cn/gzfw/nsgb/'
MWR = 'http://xxfb.mwr.cn/'
TABLES = {
    'annual': ('平台导入/四站年水沙_1950-2025.csv', ANNUAL),
    'wen': ('', ANNUAL),
    'daily': ('平台导入/利津逐日流量含沙量_2015-2021.csv', ['利津']),
    'history': ('资料摘录/历史逐日/{}_历史逐日.csv', SEVEN),
    'qsc': ('资料摘录/七站日均流量与含沙量_1998-2000.csv', SEVEN),
    'qsr': ('资料摘录/七站日均流量与输沙率_2002.csv', SEVEN),
    'xs': ('资料摘录/实测大断面_原表点列.csv', ANNUAL),
    'profile': ('资料摘录/典型断面_六期.csv', CROSS),
    'bed': ('资料摘录/七站实测床沙D50.csv', SEVEN),
    'bank': ('资料摘录/公报_七站平滩流量.csv', SEVEN),
    'reach': ('资料摘录/公报_六段冲淤及引水引沙.csv', SEVEN),
}


def archive():
    for base in (ROOT.parent, ROOT.parent.parent, ROOT.parent.parent.parent):
        folder = base/'Data'/ARCHIVE
        if folder.is_dir():
            return folder
    return ROOT/'data'/ARCHIVE


def _path(folder, key, name):
    if key not in TABLES or name not in TABLES[key][1]:
        raise ValueError('该站没有这类资料。')
    if key=='wen':
        return ROOT/'samples/annual.csv'
    return folder/TABLES[key][0].format(name)


def _rows(path, name):
    with path.open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            if name in (row.get('站名'),row.get('原始站名'),row.get('起点站'),row.get('终点站')):
                yield row


def station_csv(folder, key, name):
    path = _path(folder,key,name)
    if not path.is_file():
        raise ValueError('原表已移动，请刷新站点目录。')
    buf = io.StringIO(newline='')
    for i,row in enumerate(_rows(path,name)):
        if not i:
            writer = csv.DictWriter(buf,fieldnames=row.keys())
            writer.writeheader()
        writer.writerow(row)
    if not buf.tell():
        raise ValueError('该表没有对应站点记录。')
    return buf.getvalue().encode('utf-8-sig')


@lru_cache(maxsize=64)
def _summary(path, stamp, name, key):
    dates = set()
    rows = valid = 0
    counts = dict.fromkeys(('流量','含沙量','输沙率','水位'),0)
    for row in _rows(path,name):
        rows += 1
        if key=='reach':
            dates.update((row['冲淤起月'],row['冲淤止月']))
            continue
        if key=='history':
            for column in counts:
                if row.get(column+'原值'):
                    counts[column] += 1
        date = row.get('测次日期') or row.get('日期') or row.get('年份')
        if date:
            dates.add(date)
        if row.get('流量原值') and row.get('输沙率原值'):
            valid += 1
    if not rows:
        return ''
    if key=='reach':
        return f'{min(dates)}—{max(dates)} · {rows} 条相邻河段记录'
    years = sorted({d[:4] for d in dates})
    period = '—'.join(dict.fromkeys([years[0],years[-1]])) if years else ''
    if key in ('xs','profile'):
        return f'{period} 年 · {len(dates)} 个日期 · {rows:,} 点'
    if key=='qsr':
        return f'{period} 年 · 两列有值 {valid} 天'
    if key=='history':
        values = '、'.join(f'{name} {n:,}' for name,n in counts.items())
        return f'{period} 年 · {rows:,} 行。非空行数为{values}。'
    return f'{period} 年 · {rows:,} 行'


def _files(folder, name, role):
    files = []
    def add(key,label,period,note,url,external=None):
        local = False
        if key in TABLES:
            p = _path(folder,key,name)
            if p.is_file():
                summary = _summary(p,p.stat().st_mtime_ns,name,key)
                if summary:
                    period,local = summary,True
        elif external:
            local = external.is_file()
        files.append(dict(id=key,label=label,period=period,note=note,url=url,
                          local=local,csv=local and key in TABLES))

    originals = folder/'原始资料'
    if role=='rsvr':
        if name in STORAGE:
            add('storage','库容变化',STORAGE[name]+' 年','年变化量，原始压缩包内水库蓄量变化表。',YU,
                originals/'grzcrfjvjr/17站资料.zip')
        return files
    if name in ANNUAL:
        annual = _path(folder,'annual',name).is_file()
        add('annual' if annual else 'wen','年径流量、年输沙量','1950—2022 年',
            '亿 m³、亿 t。1950—2022 年取自 Wen。'+('2023—2025 年取自黄河泥沙公报，逐年出处见表。' if annual else ''),WEN)
    if name=='利津':
        add('daily','日均流量、含沙量','2015—2021 年','日均流量和含沙量可用于过境日配流。输沙率列留空。','https://data.mendeley.com/datasets/vskktt3v3k/1')
    if name in SEVEN:
        add('history','历史逐日水沙、水位','截至 1997 年','各列覆盖不同，含缺测与原始零值。除含沙量外单位待核。'+('夹河滩缺可用的输沙率日表。' if name=='夹河滩' else ''),XU)
        add('qsc','日均流量、含沙量原列','1998—2000 年','原表单位待核。'+('艾山含沙量列变量存疑，保留原文，暂勿定量使用。' if name=='艾山' else ''),XU)
        add('qsr','日均流量、输沙率','2002 年','原表单位待核，缺测日保留空值。',XU)
        if name in CROSS:
            add('profile','典型断面点列','两期','横向距离与高程均为 m。高程基准和两岸桩位待核。',CAO)
        if name in ANNUAL:
            add('xs','历史大断面点列','1965—1997 年间','部分测次。起点距与河底高程单位、基准及桩位待核。',XU)
        if name in ('夹河滩','高村','泺口','利津'):
            add('eds','断面地貌单元冲淤面积','1966—2014 年','分单元面积，原表以断面为单位。','https://geodoi.ac.cn/webcn/doi.aspx?Id=3106',
                folder.parent/'Eds_YellowRiver_1966-2014/Eds_YellowRiver_1966-2014.xlsx')
        add('bed','实测床沙 D50','单个年份','床沙中值粒径（mm），各站采样年份不同。',CAO)
        add('bank','汛前、汛后平滩流量','2023—2025 年','相应水位及基准按各年公报原表。',BULLETIN)
        add('reach','相邻河段冲淤量','2022.10—2025.10','断面法净冲淤量（亿 m³），负冲正淤。引水引沙另按日历年。',BULLETIN)
    if name in PERIODS:
        add('period','分期流量、悬沙浓度','1952—2019 年间','17 站资料包中，按汛期及非汛期分四个时段统计。',YU,originals/'grzcrfjvjr/17站资料.zip')
    if name in YEARLY:
        add('long','干流年径流与输沙','1956—2024 年','独立来源，原表口径单列。','https://doi.org/10.6084/m9.figshare.29929898.v1',
            originals/'29929898/Annual streamflow and sediment load in the mainstream of the Yellow River.xlsx')
    return files


def describe(sites, folder):
    result = []
    for s in sites:
        name = s['name']
        rec = RECORDS.get((name,s['river'],s['province']))
        if s['type']=='paper' and not s.get('ref') and rec and rec.get('pos')==[s['lon'],s['lat']]:
            s = dict(s,ref=rec['ref'])
        if s['type']=='rsvr':
            role,source,url,note = 'rsvr','全国水雨情信息',MWR,'公开站网标注为水库站。具体库水位和出入库流量资料需逐项核实。'
        elif rec:
            role,source,note = rec['role'],rec['source'],rec['note']
            url = EVIDENCE['sources'][source]
        else:
            role,source,url,note = 'unknown','全国水雨情信息',MWR,'原目录只标注河道站，专业类别和测验项目待核。'
        files = _files(folder,name,role) if s['river']=='黄河' and role in ('hydro','rsvr') else []
        sediment = (any(f['id'] in ('annual','wen','period','history','long') for f in files)
                    or bool(rec and role=='hydro' and rec.get('sediment')))
        result.append(dict(s,role=role,source=source,url=url,note=note,files=files,sediment=sediment,
                           gauge=rec.get('gauge','') if rec and role!='rsvr' else ''))
    return result


def catalog(home,folder):
    p = home/'basin-stations.json'
    if p.is_file():
        sites = json.loads(p.read_text('utf-8-sig'))
    else:
        sites = [dict(name=r['name'],river=r['river'],province=r['province'],type='paper',
                      ref=r['ref'],lon=r['pos'][0],lat=r['pos'][1])
                 for r in RECORDS.values() if 'pos' in r]
    return dict(local=p.is_file(),sites=describe(sites,folder))
