"""沿固定直线分割像元，按前、后两期共同有效部分统计水体交长。"""

import math
import numpy as np

if __package__:
    from . import geo
else:
    import geo
from rasterio.io import MemoryFile


_XY = ("起点X", "起点Y", "终点X", "终点Y")


def _lines(rows, geographic):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 3000:
        raise ValueError("请输入 1～3000 条测线，超出时分批处理。")
    used = set()
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or any(k not in row for k in ("断面编号", *_XY)):
            raise ValueError("测线表需要断面编号、起点X、起点Y、终点X、终点Y。")
        sid = str(row["断面编号"]).strip() if row["断面编号"] is not None else ""
        if not sid or sid in used or len(sid)>128:
            raise ValueError(f"测线第 {i} 条断面编号为空、重复或超过128个字符。")
        used.add(sid)
        x0,y0,x1,y1 = [geo._number(row[k],f"测线 {sid} 的{k}") for k in _XY]
        if x0==x1 and y0==y1:
            raise ValueError(f"测线 {sid} 的两端重合。")
        if geographic:
            if max(abs(x0),abs(x1))>180 or max(abs(y0),abs(y1))>=90:
                raise ValueError(f"测线 {sid} 需要经度 X、纬度 Y，请检查坐标系。")
            if max(abs(x1-x0),abs(y1-y0))>.5:
                raise ValueError(f"测线 {sid} 跨度超过 0.5°，请用适合研究区的米制投影。")
        elif max(abs(x0),abs(y0),abs(x1),abs(y1))>1e9:
            raise ValueError(f"测线 {sid} 投影坐标异常，请检查单位。")
        yield sid,x0,y0,x1,y1


def _knots(start, change, limit):
    """线段参数 u∈[0,1]，仅在栅格内部的边界及外框上切割。"""
    if not change:
        return np.empty(0)
    lo,hi=sorted((start,start+change))
    a,b=max(0,math.ceil(lo)),min(limit,math.floor(hi))
    if b<a:
        return np.empty(0)
    return (np.arange(a,b+1)-start)/change


def _lengths(x0,y0,x1,y1,mid,du,geographic_code):
    if not geographic_code:
        return math.hypot(x1-x0,y1-y0)*du
    # 对角度平面直线逐微段计算参考椭球上的弧长。中点法适用于本区短线。
    f=1/(298.257223563 if geographic_code==4326 else 298.257222101)
    e2=f*(2-f)
    phi=np.deg2rad(y0+(y1-y0)*mid)
    d=1-e2*np.sin(phi)**2
    N=6378137/np.sqrt(d)
    M=N*(1-e2)/d
    return np.hypot(N*np.cos(phi)*math.radians(x1-x0),M*math.radians(y1-y0))*du


def _measure_line(sid,x0,y0,x1,y1,t,grid,code):
    h,w=grid.shape
    x,y=(x0-t.c)/t.a,(y0-t.f)/t.e
    dx,dy=(x1-x0)/t.a,(y1-y0)/t.e
    if not all(math.isfinite(v) for v in (x,y,dx,dy,x+dx,y+dy)):
        raise ValueError("测线坐标超出数值范围，请检查栅格像元尺寸与原点。")
    cuts=np.sort(np.clip(np.r_[0.,_knots(x,dx,w),_knots(y,dy,h),1.],0.,1.))
    # 穿过像元角点时，仅保留一次切割，防止零长片段错误截断水体。
    cuts=cuts[np.r_[True,np.diff(cuts)>1e-12]]
    cuts[-1]=1.
    du=np.diff(cuts)
    mid=cuts[:-1]+du*.5
    seg=_lengths(x0,y0,x1,y1,mid,du,code)
    if seg.sum()<=0 or not np.isfinite(seg).all():
        raise ValueError(f"测线 {sid} 长度无效，请核查端点。")
    flags=[]
    # 位于某条格网线时，固定取增列或增行一侧，避免方向调换导致不同结果。
    for v,d in ((x,dx),(y,dy)):
        if not d and abs(v-round(v))<1e-9:
            flags.append("沿像元边界")
            break
    if not dx and abs(x-round(x))<1e-9:
        x=round(x)
    if not dy and abs(y-round(y))<1e-9:
        y=round(y)
    xx,yy=x+dx*mid,y+dy*mid
    inside=(xx>=0)&(xx<w)&(yy>=0)&(yy<h)
    vals=np.full(len(mid),255,dtype=np.uint8)
    vals[inside]=grid[yy[inside].astype(int),xx[inside].astype(int)]
    valid=vals!=255
    if not inside.any():
        flags.append("测线在图外")
    elif not inside.all():
        flags.append("部分越界")
    if (inside & ~valid).any():
        flags.append("含缺测")
    total=float(seg.sum())
    ok=float(seg[valid].sum())
    a=b=delta=n1=n2=None
    if ok:
        def stats(bit,name):
            wet=valid & ((vals & bit)!=0)
            if wet[0] or wet[-1]:
                flags.append(name+"水体触及测线端点")
            if np.any(wet[:-1]&~valid[1:]) or np.any(wet[1:]&~valid[:-1]):
                flags.append(name+"水体被截断")
            if not wet.any():
                flags.append(name+"未检出水体")
            return float(seg[wet].sum()), int(np.count_nonzero(wet & ~np.r_[False,wet[:-1]]))
        a,n1=stats(1,"前期")
        b,n2=stats(2,"后期")
        delta=round(b-a,3)
        a,b=round(a,3),round(b,3)
    else:
        flags.append("无有效覆盖")
    return {"断面编号":sid,"前期交长_m":a,"后期交长_m":b,"交长变化_m":delta,
            "前期连续段数":n1,"后期连续段数":n2,"有效覆盖率_pct":round(100*ok/total,3),
            "质量标记":"、".join(flags) or "完整覆盖","测线全长_m":round(total,3),"有效长度_m":round(ok,3),
            "起点X":x0,"起点Y":y0,"终点X":x1,"终点Y":y1}


def measure(diff_tif: bytes, rows: list[dict], opts: dict):
    """输入 geo.analyze 导出的分类图与同坐标系直线端点。可选 opts.crs 核对 EPSG。"""
    if not isinstance(opts,dict):
        raise ValueError("测线参数须为字典。")
    if not isinstance(diff_tif,bytes) or diff_tif[:4] not in geo._TIF_HEADERS or len(diff_tif)>96*1024**2:
        raise ValueError("需要本平台导出的两期分类 GeoTIFF。")
    rio=geo.rasterio
    try:
        with rio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",GDAL_PAM_ENABLED="NO",PROJ_NETWORK="OFF"), \
                MemoryFile(diff_tif) as mem, mem.open(driver="GTiff",GEOREF_SOURCES="INTERNAL") as ds:
            if ds.driver!="GTiff" or ds.count!=1 or ds.dtypes!=("uint8",) or ds.nodata!=255:
                raise ValueError("分类栅格需为单波段 8 位整数，0～3 为分类值，255 为 NoData。")
            if ds.width*ds.height>geo._MAX_CELLS or max(ds.shape)>25000 or math.prod(ds.block_shapes[0])>96*1024**2:
                raise ValueError("分类图过大，请先选择较小的测区。")
            crs,t=ds.crs,ds.transform
            if not crs or t.b or t.d or t.a<=0 or t.e>=0 or not all(map(math.isfinite,t)):
                raise ValueError("需要北向上、带地理参考的分类栅格。")
            if opts.get("crs") and str(opts["crs"]).upper() not in (crs.to_string().upper(),str(crs.to_epsg())):
                raise ValueError("测线与栅格坐标系不一致，请使用相同坐标系。")
            code=None
            notes=[]
            if crs.is_projected and math.isclose(crs.linear_units_factor[1],1):
                notes.append("按米制投影网格切分测线，累加水体像元内实际线段长度。")
                if crs.to_epsg()==3857:
                    notes.append("Web Mercator 存在距离变形，正式研究请改用当地适用的米制投影。")
            elif crs.is_geographic and crs.to_epsg() in (4326,4490):
                code=crs.to_epsg()
                notes.append("经纬网以直线求交，按各段中纬度与参考椭球近似计算米制弧长。限本地短线，单条经纬跨度各不超过0.5°。")
            else:
                raise ValueError("仅支持米制投影、WGS84（4326）或 CGCS2000（4490）经纬网。")
            grid=ds.read(1)
            if np.any((grid>3)&(grid!=255)):
                raise ValueError("分类值必须为 0、1、2、3 或 255，请导入本平台两期分类成果。")
    except rio.errors.RasterioError as exc:
        raise ValueError("分类图无法读取，请核对文件格式及空间参考。") from exc
    out=[_measure_line(*line,t,grid,code) for line in _lines(rows,code)]
    notes += [
        "输入坐标采用分类图原坐标系，X 为东坐标或经度，Y 为北坐标或纬度。示意线用于功能演示，未对应实测桩位。",
        "按两期共同有效部分累加各段交长。变化为后期减前期，覆盖率为有效长度占整线长度的百分比。无有效覆盖时交长留空。",
        "相邻水体像元合为连续段，缺测截断连续性。测线沿像元边界时取增列或增行侧。端点触水、越界及缺测须复核。",
        "交长受方向、分辨率和水位影响，连续段数需结合影像识别汊道。平面交长不能直接用于计算河床冲淤体积。",
    ]
    return {"rows":out,"notes":notes,"crs":crs.to_string()}
