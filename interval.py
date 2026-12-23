"""按相邻两次实测日期间的日序列汇总。"""
from datetime import date, timedelta
from math import fsum
from hub import _hydro

def totals(rows, before, after, station=''):
    groups=_hydro(rows)
    if not station and len(groups)==1: station=next(iter(groups))
    if not station or station not in groups: raise ValueError('请选择逐日表中唯一的配流站，或直接填写站名。')
    start,stop=map(date.fromisoformat,(before,after))
    n=(stop-start).days
    if n<1: raise ValueError('请核对测次先后顺序。')
    group=groups[station]
    flows,loads,missing=[],[],[]
    approx=0
    for i in range(n):
        day=start+timedelta(days=i)
        q,s,est=group.get(day,(None,None,False))
        if q is not None: flows.append(q)
        if s is not None: loads.append(s)
        if q is None or s is None:
            missing.append({'站名':station,'日期':day.isoformat(),'流量缺测':'是' if q is None else '',
                            '输沙缺测':'是' if s is None else ''})
        approx+=est
    runoff=fsum(flows)*86400/1e8 if flows else None
    sediment=fsum(loads)*86400/1e4 if loads else None
    return {'summary':[{'站名':station,'前期测次_含':before,'后期测次_不含':after,'间隔天数':n,
              '径流有效日':len(flows),'输沙有效日':len(loads),'按流量和含沙量估算日':approx,
              '区间径流量_亿m3':runoff if len(flows)==n else None,'区间输沙量_万t':sediment if len(loads)==n else None,
              '有效日径流量_亿m3':runoff,'有效日输沙量_万t':sediment}],
            'missing':missing,'demo':any('模拟' in str(x.get('来源','')) for x in rows),
            'notes':['按前测日零时至后测日零时汇总日均数据。测量时刻、洪峰传播和沿程来水来沙应另行核对。',
                     '区间水沙量为所选水文站的通量。断面冲淤面积与河段体积单列，泥沙收支还需边界通量、引水及容重资料。']}
