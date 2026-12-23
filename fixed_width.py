"""以首个可用年份的法线为固定测线，在同一投影网格上逐年累计水面交长。"""

import math
import numpy as np

if __package__:
    from . import transects
else:
    import transects


def _profile(section, t, inside):
    """向两端延长，按网格线切分一次，保留研究区内各段的行列与实际长度。"""
    if not section.get("width") or len(section["points"]) != 2:
        return
    h,w = inside.shape
    a,b = np.array([~t @ tuple(p) for p in section["points"]])
    direction = b-a
    size = np.linalg.norm(direction)
    if not size:
        return
    step = direction * (2*math.hypot(w,h)/size)
    start = (a+b-step)*.5
    # 与单期测线保持相同约定，沿格网线时取增列或增行一侧。
    for i in range(2):
        if abs(step[i]) < 1e-9:
            step[i] = 0
            if abs(start[i]-round(start[i])) < 1e-9:
                start[i] = round(start[i])
    u = np.sort(np.r_[transects._knots(start[0],step[0],w),
                      transects._knots(start[1],step[1],h)])
    if len(u) < 2:
        return
    u = u[np.r_[True,np.diff(u)>1e-12]]
    mid = (u[1:]+u[:-1])*.5
    x,y = np.floor(start[:,None]+step[:,None]*mid).astype(int)
    hits = np.flatnonzero((x>=0)&(x<w)&(y>=0)&(y<h))
    hits = hits[inside[y[hits],x[hits]]]
    if not hits.size or hits[-1]-hits[0]+1 != hits.size:
        return
    x0,y0 = t @ tuple(start+step*u[hits[0]])
    x1,y1 = t @ tuple(start+step*u[hits[-1]+1])
    lengths = np.diff(u)[hits]*math.hypot(step[0]*t.a,step[1]*t.e)
    line = {"沿程_m":section["chainage"],"起点X":float(x0),"起点Y":float(y0),
            "终点X":float(x1),"终点Y":float(y1),"测线全长_m":round(float(lengths.sum()),3)}
    return line,(y[hits],x[hits]),lengths


def _read(mask, cells, lengths):
    values = mask[cells]
    valid = values <= 1
    wet = values == 1
    flags = []
    if not valid.all():
        flags.append("含缺测")
    if wet[0] or wet[-1]:
        flags.append("水体触及测线端点")
    complete = not flags
    count = int(np.count_nonzero(wet & ~np.r_[False,wet[:-1]]))
    if complete and count > 1:
        flags.append("多段水体，需复核")
    if complete and not count:
        flags.append("未检出水体")
    return {"水面总交长_m":round(float(lengths[wet].sum()),3) if complete else None,
            "连续段数":count if complete else None,
            "有效覆盖率_pct":round(float(100*lengths[valid].sum()/lengths.sum()),3),
            "质量标记":"、".join(flags) or "完整覆盖"}


def measure(frames):
    """frames 按时间排列，使用同一北向上米制网格和研究区。"""
    empty = {"rows":[],"notes":["未找到两端在岸上且沿线完整覆盖的基年法线。请核查研究区边界和掩膜。"]}
    if not frames:
        return empty
    shape = frames[0]["mask"].shape
    t = frames[0]["transform"]
    inside = frames[0].get("inside")
    if inside is None:
        inside = np.ones(shape, dtype=bool)
    for f in frames:
        if (f["mask"].shape != shape or not t.almost_equals(f["transform"])
                or inside.shape != shape or not np.array_equal(f.get("inside",inside),inside)):
            raise ValueError("固定测线需要相同网格和研究范围。")

    rows = []
    for base in frames:
        sections = (base.get("axis") or {}).get("sections",[])
        kept = 0
        for section in sections:
            profile = _profile(section,t,inside)
            if profile is None:
                continue
            line,cells,lengths = profile
            initial = _read(base["mask"],cells,lengths)["水面总交长_m"]
            if not initial:
                continue
            kept += 1
            results = [_read(f["mask"],cells,lengths) for f in frames]
            comparable = all(r["水面总交长_m"] is not None for r in results)
            for f,r in zip(frames,results):
                value = r["水面总交长_m"]
                rows.append({"年份":f["year"],"基年":base["year"],"断面编号":f"F{kept:03d}",
                             **line,**r,"较基年变化_m":round(value-initial,3) if value is not None else None,
                             "全期可比":"是" if comparable else "否"})
        if kept:
            rows.sort(key=lambda r:r["年份"])
            return {"rows":rows,"notes":[
                f"固定测线取自 {base['year']} 年中心线法线，延长至研究区边界。共保留 {kept} 条，排除 {len(sections)-kept} 条。",
                "水面总交长累计测线穿越的全部水段，含支汊与孤立水体。多段水体需核对河道边界。",
                "沿线缺测或端点触水时交长留空，完整覆盖且未检出水体时取 0。全期比较使用全期可比测线。"
            ]}
    return empty
