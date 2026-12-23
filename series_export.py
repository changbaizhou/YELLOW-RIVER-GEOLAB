"""多年分析导出。原始掩膜保留 UTM 网格，线要素按经度、纬度写入 GeoJSON。"""
import base64
import csv
from datetime import date
from hashlib import sha256
import io
import json
import math
import re
import zipfile

import geo
import hub
import numpy as np
from rasterio.io import MemoryFile
from rasterio.warp import transform


_MB = 1024**2
_TABLES = {
    "rows": ("annual.csv", "年份,日期,共同区水面_km2,连续水宽中位数_m,影像ID"),
    "fixed": ("fixed.csv", "年份,基年,断面编号,水面总交长_m,质量标记"),
    "widths": ("widths.csv", "年份,日期,编号,沿程_m,连续水宽_m,质量标记"),
    "stats": ("stats.csv", "年份,目录景数,合格景数,状态,说明"),
    "attempts": ("attempts.csv", "年份,日期,年内排序,处理结果,影像ID"),
    "candidates": ("candidates.csv", "年份,年内排序,日期,云量(%),影像ID"),
}


def _cell(value):
    if isinstance(value, str):
        if len(value) > 8192:
            raise ValueError("表格文本过长。")
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
    if value is not None and (not isinstance(value, (int, float)) or not math.isfinite(value)):
        raise ValueError("表格中出现异常数值或嵌套字段。")
    return value


def _csv(records, empty_header, demo):
    keys = {}
    for row in records:
        if not isinstance(row, dict) or len(row) > 100:
            raise ValueError("导出表格行异常。")
        keys.update(dict.fromkeys(row))
        if len(keys) > 100:
            raise ValueError("导出列数过多。")
    fields = list(keys) or empty_header.split(",")
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow([_cell(k) for k in fields] + ["模拟标识"])
    for row in records:
        writer.writerow([_cell(row.get(k)) for k in fields] + ["含模拟数据" if demo else ""])
        if out.tell() > 64 * _MB:
            raise ValueError("单张导出表过大，请减少年份。")
    return out.getvalue().encode("utf-8-sig")


def _mask(frame):
    year, day, sid, crs = (frame[k] for k in ("year", "date", "sid", "crs"))
    if type(year) is not int or not 1982 <= year <= 9999 or date.fromisoformat(day).year != year:
        raise ValueError("掩膜日期与年份不一致。")
    if not (hub.LANDSAT.fullmatch(sid) or hub.SENTINEL.fullmatch(sid)):
        raise ValueError("影像编号无效。")
    if not re.fullmatch(r"EPSG:32[67](?:0[1-9]|[1-5][0-9]|60)", crs):
        raise ValueError("仅支持 WGS84 UTM 坐标系。")
    if not isinstance(frame["tif"],str) or len(frame["tif"]) > 2*_MB:
        raise ValueError("单景掩膜过大或编码异常。")
    raw = base64.b64decode(frame["tif"],validate=True)
    if raw[:4] not in geo._TIF_HEADERS:
        raise ValueError("掩膜需要 GeoTIFF。")
    with MemoryFile(raw) as mem, mem.open(driver="GTiff", GEOREF_SOURCES="INTERNAL") as ds:
        t = ds.transform
        if (ds.crs != crs or ds.count != 1 or max(ds.shape) > 1024 or ds.dtypes[0] != "uint8"
                or ds.nodata != 255 or math.prod(ds.block_shapes[0]) > 4*_MB
                or not all(map(math.isfinite,t)) or t.a not in (20,30) or t.e != -t.a or t.b or t.d
                or ds.tags().get("product_id") != sid or not np.isin(ds.read(1),(0,1,255)).all()):
            raise ValueError(f"{year} 年的掩膜、网格或产品编号与分析结果不符。")
        return raw, ds.bounds


def _number(x):
    if type(x) not in (int,float) or not math.isfinite(x) or x < 0:
        raise ValueError("导出长度或距离异常。")
    return x


def _lines(name, frame, fixed):
    axis = frame.get("axis")
    if name == "fixed":
        for r in fixed:
            value = r["水面总交长_m"]
            yield [[r["起点X"],r["起点Y"]],[r["终点X"],r["终点Y"]]], dict(
                line_id=r["断面编号"], base_year=r["基年"], chain_m=r["沿程_m"],
                water_m=_number(value) if value is not None else None, change_m=r["较基年变化_m"],
                flag=r["质量标记"], comparable=int(r["全期可比"]=="是"))
    elif axis and name == "centerlines":
        yield axis["center"], dict(length_m=_number(axis["length"]))
    elif axis:
        for i, section in enumerate(axis["sections"],1):
            if section["width"] is not None:
                yield section["points"], dict(normal_id=f"N{i:03d}", chain_m=_number(section["chainage"]),
                                              width_m=_number(section["width"]), flag=section["flag"])


def _features(name, frame, bounds, fixed, demo):
    # 同一帧的线坐标一起投影，避免逐条创建投影转换。
    properties = dict(year=frame["year"], date=frame["date"], sid=frame["sid"], demo=int(demo))
    left,bottom,right,top = bounds
    xs,ys,lines = [],[],[]
    for points, attrs in _lines(name,frame,fixed):
        if not (2 <= len(points) <= 100000) or name != "centerlines" and len(points) != 2:
            raise ValueError("导出线要素顶点数异常。")
        for x,y in points:
            if not (left-.001 <= x <= right+.001 and bottom-.001 <= y <= top+.001):
                raise ValueError("导出线要素超出对应掩膜范围。")
            xs.append(x)
            ys.append(y)
        lines.append((len(points),attrs))
    if not lines:
        return
    lon,lat = transform(frame["crs"],4326,xs,ys)
    coordinates = [[round(x,8),round(y,8)] for x,y in zip(lon,lat)]
    start = 0
    for size, attrs in lines:
        yield dict(type="Feature",properties={**properties,**attrs},
                   geometry=dict(type="LineString",coordinates=coordinates[start:start+size]))
        start += size


def _json(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()


def _accuracy(validation,frames):
    """只导出同日同产品的精度，逐景保留参考资料来源。"""
    scores = validation["rows"]
    allowed = {(f["date"],f["sid"]) for f in frames}
    if not isinstance(scores,list) or not 1<=len(scores)<=len(allowed):
        raise ValueError("水体精度记录数与影像不符。")
    for row in scores:
        pair = (row["日期"],row["影像ID"])
        if pair not in allowed:
            raise ValueError("精度表日期或产品编号不符，或同一影像重复。")
        allowed.remove(pair)
    return scores


def _write(result, archive):
    frames = result.get("frames",[])
    if not isinstance(frames,list) or len(frames)>60:
        raise ValueError("每包最多 60 景年度掩膜。")
    for key in _TABLES:
        records = result.get(key,[])
        if not isinstance(records,list) or len(records) > (180000 if key in ("fixed","widths") else 6000):
            raise ValueError("导出记录过多，请减少年份。")
    demo = bool(result.get("demo")) or any("模拟" in str(row.get("水文来源",""))
                for key in _TABLES for row in result.get(key,[]))
    meta = dict(result.get("meta",{}), demo=demo, stopped=bool(result.get("stopped")),
                notes=result.get("notes",[]), vector_crs="EPSG:4326", masks=[])
    bounds, fixed, scores = {}, {}, []
    for f in frames:
        raw, box = _mask(f)
        year = f["year"]
        if year in bounds:
            raise ValueError("每个年份仅可导出一份掩膜。")
        bounds[year],fixed[year] = box,[]
        if f.get("axis") and len(f["axis"]["sections"]) > 3000:
            raise ValueError("每景最多导出 3000 条法线。")
        path = f"masks/water_{year}.tif"
        archive.writestr(path,raw)
        mask = dict(path=path, year=year, date=f["date"], sid=f["sid"],
                    crs=f["crs"], sha256=sha256(raw).hexdigest())
        if f.get("validation"):
            validation = f["validation"]
            scores.extend(_accuracy(validation,[f]))
            mask["validation"] = {k:validation.get(k) for k in ("evidence","file")}
        meta["masks"].append(mask)
    if scores:
        archive.writestr("accuracy.csv",_csv(scores,"",demo))
    for row in result.get("fixed",[]):
        group = fixed[row["年份"]]
        if len(group) >= 3000:
            raise ValueError("每景最多导出 3000 条固定测线。")
        group.append(row)
    content = _json(meta)
    if len(content)>4*_MB:
        raise ValueError("导出参数过大。")
    archive.writestr("parameters.json",content)
    size = sum(z.file_size for z in archive.infolist())
    for name in ("centerlines","normals","fixed"):
        with archive.open(name+".geojson","w") as stream:
            stream.write(b'{"type":"FeatureCollection","features":[')
            comma = b""
            for frame in frames:
                year = frame["year"]
                for feature in _features(name, frame, bounds[year], fixed[year], demo):
                    size += stream.write(comma + _json(feature))
                    comma = b","
                    if size > 256*_MB:
                        raise ValueError("导出内容超过 256 MiB，请减少年份。")
            stream.write(b"]}")
    for key, (path, header) in _TABLES.items():
        content = _csv(result.get(key,[]), header, demo)
        size += len(content)
        if size > 256*_MB:
            raise ValueError("导出内容超过 256 MiB，请减少年份。")
        archive.writestr(path,content)


def pack(result):
    """将多年分析打包为内存 ZIP。输出文件名仅使用固定名称与校验过的整数年份。"""
    out = io.BytesIO()
    try:
        with geo.rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO", PROJ_NETWORK="OFF"):
            if (geo._wheel / "proj_data" / "proj.db").is_file():
                geo.rasterio.env.set_proj_data_search_path(str(geo._wheel / "proj_data"))
            with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED,compresslevel=4) as archive:
                _write(result,archive)
    except (KeyError,TypeError,AttributeError,IndexError,OverflowError,RecursionError,
            geo.rasterio.errors.RasterioError) as exc:
        raise ValueError("多年分析数据不完整或投影异常，请重新运行后导出。") from exc
    return out.getvalue()
