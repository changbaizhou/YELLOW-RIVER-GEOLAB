"""按同一固定测线比较两期主路径和中心所在连续水段的岸线位置。"""
from datetime import date
import math

import numpy as np

if __package__:
    from . import transects
else:
    import transects


_DOWNSTREAM = {"east":(1,0), "west":(-1,0), "north":(0,1), "south":(0,-1)}
_FEATURES = (("中心","中心线"),("左岸","左岸"),("右岸","右岸"))


def _path(frame, downstream):
    points = np.asarray(frame["axis"]["center"],dtype=float)
    if (points.ndim != 2 or points.shape[1] != 2 or len(points)<2
            or len(points)>60000 or not np.isfinite(points).all()):
        raise ValueError("中心线需要 2～60000 个有效投影坐标点。")
    delta = (points[-1]-points[0]) @ downstream
    if abs(delta) < frame["transform"].a:
        return None
    if delta < 0:
        points = points[::-1]
    steps = np.linalg.norm(np.diff(points,axis=0),axis=1)
    unique = np.r_[True,steps>0]
    return points[unique], np.r_[0.,np.cumsum(steps)][unique]


def _intersection(path, start, unit, length):
    """计算唯一穿越点的测线距离、沿河距离和测线正向所指的岸别。"""
    if path is None:
        raise ValueError("下游方向不明")
    points, chain = path
    relative = points-start
    along = relative @ unit
    # 叉积沿中心线增大时，测线终点位于下游方向的左侧。
    side = relative @ np.array([unit[1],-unit[0]])
    side[abs(side)<1e-7] = 0
    hits = []
    for i in np.flatnonzero(side[:-1]*side[1:]<0):
        u = side[i]/(side[i]-side[i+1])
        s = along[i]+u*(along[i+1]-along[i])
        if 0 <= s <= length:
            span = chain[i+1]-chain[i]
            hits.append((s,chain[i]+u*span,(side[i+1]-side[i])/span))
    # 正好穿过折点时合并相邻线段，保留两侧夹角较小的方向。
    for i in np.flatnonzero(side==0):
        if i and side[i-1]==0 and min(along[i-1:i+1])<=length and max(along[i-1:i+1])>=0:
            raise ValueError("中心线与测线重叠")
        if not 0<=along[i]<=length:
            continue
        if i+1<len(points) and side[i+1]==0:
            raise ValueError("中心线与测线重叠")
        if not i or i==len(points)-1:
            raise ValueError("中心线端点截断")
        if side[i-1]*side[i+1]>0:
            raise ValueError("中心线与测线相切")
        sine = min(-side[i-1]/(chain[i]-chain[i-1]),side[i+1]/(chain[i+1]-chain[i]),key=abs)
        hits.append((along[i],chain[i],sine))
    if not hits:
        raise ValueError("中心线与测线未相交")
    if len(hits)>1:
        raise ValueError("中心线与测线多交点")
    s,d,sine = hits[0]
    if abs(sine)<math.sqrt(.5)-1e-9:
        raise ValueError("交角小于45°")
    return s,d,1 if sine>0 else -1


def _profile(t, shape, start, vector, length):
    """两期共用一组像元边界切点，起点和终点采用原固定线坐标。"""
    h,w = shape
    x,y = (start[0]-t.c)/t.a,(start[1]-t.f)/t.e
    dx,dy = vector[0]/t.a,vector[1]/t.e
    if not dx and abs(x-round(x))<1e-9:
        x = round(x)
    if not dy and abs(y-round(y))<1e-9:
        y = round(y)
    cuts = np.sort(np.r_[0.,transects._knots(x,dx,w),transects._knots(y,dy,h),1.])
    cuts = cuts[np.r_[True,np.diff(cuts)>1e-12]]
    mid = (cuts[1:]+cuts[:-1])*.5
    col,row = np.floor(x+dx*mid).astype(int),np.floor(y+dy*mid).astype(int)
    if np.any((col<0)|(col>=w)|(row<0)|(row>=h)):
        raise ValueError("固定测线越界")
    return cuts*length, (row,col)


def _positions(mask, cells, cuts, pixel, hit):
    s,chain,sign = hit
    values = mask[cells]
    if np.any(values>1):
        raise ValueError("测线含缺测")
    if values[0] or values[-1]:
        raise ValueError("水体触及测线端点")
    wet = values==1
    a,b = np.flatnonzero(wet[1:]!=wet[:-1]).reshape(-1,2).T+1
    active = (cuts[a]<s)&(s<cuts[b])
    if not active.any():
        raise ValueError("中心线交点偏离水体")
    i,j = a[active][0],b[active][0]
    # 斜穿两格的公共角点时，至少有一个相邻水格才能维持四连通。
    y,x = (axis[i:j] for axis in cells)
    corners = np.flatnonzero((y[1:]!=y[:-1]) & (x[1:]!=x[:-1]))
    if corners.size and np.any((mask[y[corners],x[corners+1]]!=1)&(mask[y[corners+1],x[corners]]!=1)):
        raise ValueError("水体仅在角点相接")
    lo,hi = cuts[i],cuts[j]
    if hi-lo < 2*pixel-1e-7:
        raise ValueError("水宽不足两像元")
    left,right = (hi,lo) if sign>0 else (lo,hi)
    return np.array([s,left,right]),chain,sign,len(a)>1


def compare(first,last,lines,downstream):
    """面向下游，沿固定测线向左为正，向右为负。速率单位为米/年。"""
    t = first["transform"]
    if (not t.almost_equals(last["transform"]) or t.a<=0 or t.a!=-t.e or t.b or t.d
            or first["mask"].shape!=last["mask"].shape or first.get("crs")!=last.get("crs")):
        raise ValueError("迁移分析需要相同的北向上米制正方形像元网格。")
    days = (date.fromisoformat(last["date"])-date.fromisoformat(first["date"])).days
    if days<=0 or downstream not in _DOWNSTREAM:
        raise ValueError("后期日期须晚于前期，请指定下游方向。")
    frames = (first,last)
    paths = [_path(f,_DOWNSTREAM[downstream]) for f in frames]
    rows,anchors = [],[]
    result = dict(rows=rows,sinuosity=[None,None],limits=[],span=[],chord=[])
    if not lines:
        return result
    for i,(sid,x0,y0,x1,y1) in enumerate(transects._lines(lines,False)):
        row = {"断面编号":sid,"沿程_m":lines[i]["沿程_m"],"起点X":x0,"起点Y":y0,"终点X":x1,"终点Y":y1}
        rows.append(row)
        for point,name in _FEATURES:
            row[name+"位移_m"] = row[name+"速率_m年"] = None
            for period in ("前期","后期"):
                row[period+point+"X"] = row[period+point+"Y"] = None
        start = np.array([x0,y0])
        vector = np.array([x1-x0,y1-y0])
        length = math.hypot(*vector)
        unit = vector/length
        period = ""
        try:
            cuts,cells = _profile(t,first["mask"].shape,start,vector,length)
            pair = []
            for period,f,path in zip(("前期","后期"),frames,paths):
                hit = _intersection(path,start,unit,length)
                pair.append(_positions(f["mask"],cells,cuts,t.a,hit))
        except ValueError as exc:
            row["质量标记"] = period+str(exc)
            continue
        (a,d1,sign,multi1),(b,d2,side,multi2) = pair
        if sign!=side:
            row["质量标记"] = "两期局部下游方向相反"
            continue
        row["质量标记"] = "多段水体，需复核" if multi1 or multi2 else "完整覆盖"
        anchors.append((sid,np.array([d1,d2]),start+np.outer([a[0],b[0]],unit)))
        for j,(point,name) in enumerate(_FEATURES):
            delta = float(sign*(b[j]-a[j]))
            row[name+"位移_m"] = round(delta,3)
            row[name+"速率_m年"] = round(delta*365.2425/days,3)
            for period,s in (("前期",a[j]),("后期",b[j])):
                x,y = start+unit*s
                row[period+point+"X"] = round(float(x),3)
                row[period+point+"Y"] = round(float(y),3)

    if len(anchors)>=2:
        a,b = anchors[0],anchors[-1]
        delta = b[1]-a[1]
        chord = np.linalg.norm(b[2]-a[2],axis=1)
        if delta[0]*delta[1]>0 and np.all(chord>=t.a):
            span = np.abs(delta)
            result.update(limits=[a[0],b[0]], span=span.round(3).tolist(), chord=chord.round(3).tolist(),
                          sinuosity=(span/chord).round(6).tolist())
    return result
