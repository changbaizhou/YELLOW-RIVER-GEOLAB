"""平面迁移的两期水面分类及 GIS 成果包。"""
import base64
from datetime import date
from hashlib import sha256
import io
import math
import re
import zipfile

import numpy as np
from PIL import Image

import geo
import hub
from series_export import _accuracy, _csv, _json, _MB
from water_validation import position_template
from rasterio.io import MemoryFile
from rasterio.warp import transform


_COLORS = {0:(242,240,232), 1:(217,119,52), 2:(0,157,136), 3:(39,100,139), 255:(193,203,210)}
_CLASSES = {0:"两期非水", 1:"仅前期水", 2:"仅后期水", 3:"两期有水", 255:"缺测或范围外"}
_TABLES = {
    "summary":("summary.csv",1,"前期日期,后期日期"),
    "rows":("migration.csv",3000,"断面编号,沿程_m,中心线位移_m,左岸位移_m,右岸位移_m,质量标记"),
    "trend":("trend.csv",60,"年份"),
    "track":("track.csv",180000,"年份,断面编号")
}
_POSITIONS = (("中心","center"),("左岸","left"),("右岸","right"))


def _pair(first, last):
    if (first["crs"] != last["crs"] or not re.fullmatch(r"EPSG:32[67](?:0[1-9]|[1-5][0-9]|60)",first["crs"])
            or first["pixel"] != last["pixel"] or first["pixel"] not in (20,30)):
        raise ValueError("两期应采用同一 UTM 坐标系和分辨率。")
    if first["date"] >= last["date"] or first["sid"] == last["sid"]:
        raise ValueError("请选择时间先后不同的两景影像。")
    for f in (first,last):
        if (type(f["year"]) is not int or date.fromisoformat(f["date"]).year != f["year"]
                or not (hub.LANDSAT.fullmatch(f["sid"]) or hub.SENTINEL.fullmatch(f["sid"]))):
            raise ValueError("影像日期、年份或产品编号无效。")
    return dict(from_sid=first["sid"], to_sid=last["sid"], from_date=first["date"], to_date=last["date"])


def _areas(values,pixel):
    counts = np.bincount(values.ravel(),minlength=4)
    valid = int(counts[:4].sum())
    if not valid:
        raise ValueError("两期没有共同有效像元。")
    return {name:int(n)*pixel**2/1e6 for name,n in zip(("valid","loss","gain","stable"),(valid,*counts[1:4]))}


def change(first,last):
    """仅在共同有效像元上分类，保留原始 UTM 网格。"""
    tags = _pair(first,last)
    a,b,t = first["mask"],last["mask"],first["transform"]
    if (t != last["transform"] or not all(map(math.isfinite,t)) or t.a != first["pixel"]
            or t.b or t.d or t.e != -t.a or a.shape != b.shape or a.ndim != 2 or not a.size
            or max(a.shape)>1024 or not all(np.isin(mask,(0,1,255)).all() for mask in (a,b))):
        raise ValueError("需要同网格、每边至多 1024 像元的两期 0/1/255 掩膜。")
    values = (a==1).astype(np.uint8)
    values[b==1] += 2
    values[(a==255)|(b==255)] = 255
    area = _areas(values,t.a)
    palette = np.zeros((256,3),np.uint8)
    for k,v in _COLORS.items():
        palette[k] = v
    png = io.BytesIO()
    Image.fromarray(palette[values]).save(png,format="PNG")
    with MemoryFile() as mem:
        with mem.open(driver="GTiff",height=a.shape[0],width=a.shape[1],count=1,dtype="uint8",
                      transform=t,crs=first["crs"],nodata=255,compress="DEFLATE") as ds:
            ds.write(values,1)
            ds.write_colormap(1,_COLORS)
            ds.set_band_description(1,"0=neither 1=before_only 2=after_only 3=both 255=nodata")
            ds.update_tags(**tags)
        tif = mem.read()
    return dict(area=area,png=base64.b64encode(png.getvalue()).decode(),tif=base64.b64encode(tif).decode())


def _raster(result):
    first,last = result["first"],result["last"]
    tags = _pair(first,last)
    if not isinstance(result["tif"],str) or len(result["tif"])>2*_MB:
        raise ValueError("变化栅格过大或编码异常。")
    raw = base64.b64decode(result["tif"],validate=True)
    if raw[:4] not in geo._TIF_HEADERS:
        raise ValueError("水面变化栅格应为 GeoTIFF。")
    with MemoryFile(raw) as mem, mem.open(driver="GTiff", GEOREF_SOURCES="INTERNAL") as ds:
        t = ds.transform
        if (ds.driver!="GTiff" or ds.count!=1 or max(ds.shape)>1024 or ds.dtypes[0]!="uint8"
                or ds.nodata!=255 or math.prod(ds.block_shapes[0])>4*_MB or ds.crs!=first["crs"]
                or not all(map(math.isfinite,t)) or t.a!=first["pixel"] or t.e!=-t.a or t.b or t.d
                or any(ds.tags().get(k)!=v for k,v in tags.items())
                or any(ds.shape!=(f["height"],f["width"]) or list(t)[:6]!=f["affine"] for f in (first,last))):
            raise ValueError("变化栅格与两期影像、日期或格网不一致。")
        values = ds.read(1)
        if not np.isin(values,list(_CLASSES)).all() or result["area"]!=_areas(values,t.a):
            raise ValueError("变化栅格分类或面积与分析结果不符。")
        return raw,ds.bounds


def _objects(name, first, last, rows):
    if name=="centerlines":
        for f in (first,last):
            if not 2<=len(f["center"])<=100000:
                raise ValueError("中心线顶点数异常。")
            yield f["center"], dict(year=f["year"],date=f["date"],sid=f["sid"])
        return
    for row in rows:
        attrs = dict(line_id=row["断面编号"],chain_m=row["沿程_m"],flag=row["质量标记"],
                     from_date=first["date"],to_date=last["date"])
        if len(str(attrs["line_id"]))>100 or len(str(attrs["flag"]))>500:
            raise ValueError("测线编号或质量标记过长。")
        for key,field in _POSITIONS:
            label = "中心线" if key=="中心" else key
            attrs[field+"_m"] = row[label+"位移_m"]
            attrs[field+"_m_y"] = row[label+"速率_m年"]
        if name=="transects":
            yield [[row["起点X"],row["起点Y"]],[row["终点X"],row["终点Y"]]], attrs
            continue
        for period,f in (("前期",first),("后期",last)):
            for key,field in _POSITIONS:
                x,y = row.get(period+key+"X"),row.get(period+key+"Y")
                # 缺测位置保留在测线属性表，点图层只包含可定位的记录。
                if x is None and y is None:
                    continue
                yield [[x,y]], dict(attrs,date=f["date"],kind=field)


def _layer(name,result,bounds,demo):
    left,bottom,right,top = bounds
    first,last = result["first"],result["last"]
    xs,ys,records = [],[],[]
    for points,attrs in _objects(name,first,last,result["rows"]):
        for x,y in points:
            if not (left-.001<=x<=right+.001 and bottom-.001<=y<=top+.001):
                raise ValueError("矢量坐标超出对应影像范围。")
            xs.append(x)
            ys.append(y)
        records.append((len(points),attrs))
    features = []
    if records:
        lon,lat = transform(first["crs"],4326,xs,ys)
        coords = [[round(x,8),round(y,8)] for x,y in zip(lon,lat)]
        i = 0
        for n,attrs in records:
            geom = (dict(type="Point",coordinates=coords[i]) if n==1
                    else dict(type="LineString",coordinates=coords[i:i+n]))
            features.append(dict(type="Feature",properties=dict(attrs,demo=int(demo)),geometry=geom))
            i += n
    return _json(dict(type="FeatureCollection",features=features))


def _write(result, archive):
    for k,(_,limit,_) in _TABLES.items():
        rows = result.get(k,[])
        if not isinstance(rows,list) or len(rows)>limit:
            raise ValueError("导出记录异常或过多，请缩短时间范围。")
    demo = bool(result.get("demo") or result["meta"].get("demo")) or any(
        "模拟" in str(row.get("水文来源","")) for key in _TABLES for row in result.get(key,[]))
    raw,bounds = _raster(result)
    info = dict(result["meta"],demo=demo,notes=result.get("notes",[]),vector_crs="EPSG:4326",
                raster_crs=result["first"]["crs"],area_km2=result["area"],classes=_CLASSES,
                sha256=sha256(raw).hexdigest(),**_pair(result["first"],result["last"]))
    for key,table in (("validation","rows"),("positionValidation","summary")):
        if result.get(key):
            info[key] = {k:result[key].get(k) for k in ("evidence","file",table)}
    content = _json(info)
    if len(content)>4*_MB:
        raise ValueError("导出参数过大。")
    archive.writestr("water_change.tif",raw)
    archive.writestr("parameters.json",content)
    if result.get("samples"):
        if len(result["samples"])>300:
            raise ValueError("盲判样点超过两期上限。")
        archive.writestr("validation_points.csv",_csv(result["samples"],"",False))
    if result.get("validation"):
        scores = _accuracy(result["validation"],[result["first"],result["last"]])
        archive.writestr("accuracy.csv",_csv(scores,"",demo))
    prompts = position_template(result["rows"],result["first"],result["last"])
    if prompts:
        archive.writestr("position_template.csv",_csv(prompts,"",demo))
    if result.get("positionValidation"):
        positions = result["positionValidation"]
        summary,details = positions["summary"],positions["details"]
        available = {(p["日期"],p["断面编号"]) for p in prompts}
        first,last = result["first"]["date"],result["last"]["date"]
        available.update((first+" 至 "+last,p["断面编号"]) for p in prompts
                         if p["日期"]==first and (last,p["断面编号"]) in available)
        if (not isinstance(summary,list) or not 1<=len(summary)<=8 or
                not isinstance(details,list) or not 1<=len(details)<=8*len(result["rows"]) or
                any((r["日期"],r["断面编号"]) not in available for r in details)):
            raise ValueError("岸线验证记录与迁移测线不一致。")
        archive.writestr("position_accuracy.csv",_csv(summary,"",demo))
        archive.writestr("position_details.csv",_csv(details,"",demo))
    size = sum(z.file_size for z in archive.infolist())
    for key,(name,_,header) in _TABLES.items():
        if key in ("trend","track") and not result.get(key):
            continue
        content = _csv(result[key],header,demo)
        size += len(content)
        if size>256*_MB:
            raise ValueError("导出内容超过 256 MiB，请缩短时间范围。")
        archive.writestr(name,content)
    for name in ("centerlines","transects","positions"):
        content = _layer(name,result,bounds,demo)
        size += len(content)
        if size>256*_MB:
            raise ValueError("导出内容超过 256 MiB，请缩短时间范围。")
        archive.writestr(name+".geojson",content)


def pack(result):
    """在内存中导出两期明细、可选多年记录、分类栅格及 WGS84 线点图层。"""
    out = io.BytesIO()
    try:
        with geo.rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",GDAL_PAM_ENABLED="NO",PROJ_NETWORK="OFF"):
            if (geo._wheel / "proj_data" / "proj.db").is_file():
                geo.rasterio.env.set_proj_data_search_path(str(geo._wheel / "proj_data"))
            with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED,compresslevel=4) as archive:
                _write(result,archive)
    except (KeyError,TypeError,AttributeError,IndexError,OverflowError,RecursionError,
            geo.rasterio.errors.RasterioError) as exc:
        raise ValueError("迁移结果不完整或投影异常，请重新运行后导出。") from exc
    return out.getvalue()
