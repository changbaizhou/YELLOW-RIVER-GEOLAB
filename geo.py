"""两期同网格 GeoTIFF 的分类、面积和逐列水体交长分析。所有输入输出均在内存中。"""

from contextlib import ExitStack
import hashlib
from importlib.util import find_spec
import io
import json
import math
import os
from pathlib import Path

import numpy as np
from PIL import Image

# Windows 上 PostGIS 等软件可能预设了不兼容的数据库。仅使用当前进程的 wheel 数据。
_wheel = Path(find_spec("rasterio").origin).parent
if (_wheel / "proj_data" / "proj.db").is_file():
    os.environ["PROJ_DATA"] = str(_wheel / "proj_data")
if (_wheel / "gdal_data").is_dir():
    os.environ["GDAL_DATA"] = str(_wheel / "gdal_data")

import rasterio
from rasterio.io import MemoryFile
from rasterio.windows import Window


_TIF_HEADERS = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")
_COLOR = [(246, 248, 248), (206, 117, 55), (48, 103, 173), (22, 121, 108)]
_MAX_CELLS = 40_000_000


def _integer(x, label):
    if isinstance(x, bool):
        raise ValueError(f"{label}须为整数。")
    try:
        n = int(x)
        if n != float(x):
            raise ValueError
        return n
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}须为整数。") from exc


def _number(x, label):
    try:
        n = float(x)
        if not math.isfinite(n) or isinstance(x, bool):
            raise ValueError
        return n
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}须为有限数值。") from exc


def _parameters(opts):
    mode = opts.get("mode", "mask")
    if mode == "mask":
        return {"mode": "mask"}
    if mode != "index":
        raise ValueError("请选择二值掩膜或双波段归一化差值。")
    g = _integer(opts.get("green", 1), "绿光波段")
    ir = _integer(opts.get("ir", 2), "红外波段")
    if min(g, ir) < 1 or g == ir:
        raise ValueError("波段号从 1 开始，绿光与红外须选不同波段。")
    threshold = _number(opts.get("threshold", 0), "阈值")
    scale = _number(opts.get("scale", 1), "比例系数")
    offset = _number(opts.get("offset", 0), "偏移量")
    if not -1 <= threshold <= 1 or scale <= 0:
        raise ValueError("指数阈值须在 −1 至 1 之间，比例系数须为正数。")
    return dict(mode=mode, green=g, ir=ir, threshold=threshold, scale=scale, offset=offset)


def _open(stack, buf, params, label):
    if not isinstance(buf, bytes) or buf[:4] not in _TIF_HEADERS:
        raise ValueError(f"{label}仅支持具有内嵌地理信息的 GeoTIFF 文件。")
    if len(buf) > 256 * 1024 * 1024:
        raise ValueError(f"{label}文件超过 256 MiB，请先按研究区裁剪。")
    mem = stack.enter_context(MemoryFile(buf))
    ds = stack.enter_context(mem.open(driver="GTiff", GEOREF_SOURCES="INTERNAL"))
    if ds.driver != "GTiff" or not ds.crs:
        raise ValueError(f"{label}缺少内嵌坐标参考系，请导出带空间参考的 GeoTIFF。")
    t = ds.transform
    if not all(map(math.isfinite, t)) or t.a <= 0 or t.e >= 0 or t.b or t.d:
        raise ValueError(f"{label}请使用北向上、无旋转或倾斜的网格。")
    if not 1 <= ds.count <= 128 or max(ds.width, ds.height) > 200_000:
        raise ValueError(f"{label}源图尺寸或波段数过大，请先裁剪。")
    if params["mode"] == "mask":
        if ds.count != 1:
            raise ValueError(f"{label}掩膜应为单波段，水体取 1、背景取 0。")
        if ds.nodata in (0, 1):
            raise ValueError(f"{label}的 NoData 与分类值 0 或 1 冲突。请区分背景、水体和缺测后重新导出。")
        bands = (1,)
    else:
        bands = (params["green"], params["ir"])
        if max(bands) > ds.count:
            raise ValueError(f"{label}只有 {ds.count} 个波段，请检查绿光和红外波段号。")
    for band in bands:
        dt = np.dtype(ds.dtypes[band - 1])
        if dt.kind not in "iuf":
            raise ValueError(f"{label}须使用实数栅格。")
        size = math.prod(ds.block_shapes[band - 1]) * dt.itemsize
        if ds.profile.get("interleave") == "pixel":
            size *= ds.count
        if size > 96 * 1024 * 1024:
            raise ValueError(f"{label}单个数据块太大，请改用分块存储。")
    return ds


def _region(a, b, win):
    tol = 1e-7 * min(a.transform.a, -a.transform.e)
    if a.shape != b.shape or a.crs != b.crs or not a.transform.almost_equals(b.transform, tol):
        raise ValueError("两期的坐标系、范围、分辨率或像元起点不一致。请先对齐网格，掩膜重采样用最近邻。")
    if win is None:
        win = [0, 0, a.width, a.height]
    if not isinstance(win, (list, tuple)) or len(win) != 4:
        raise ValueError("窗口应填写起始列、起始行、宽和高。")
    x, y, w, h = [_integer(i, "像元窗口参数") for i in win]
    if min(x, y) < 0 or min(w, h) < 1 or x + w > a.width or y + h > a.height:
        raise ValueError(f"窗口越界，原图宽 {a.width}、高 {a.height}，起始列和行从 0 计算。")
    if w * h > _MAX_CELLS or max(w, h) > 25_000:
        raise ValueError("请减小窗口，单次支持 4000 万像元，任一边最多 25000 像元。")
    return Window(x, y, w, h)


def _metrics(crs, t, bounds, height, notes):
    """返回逐行单像元面积（km²）和南北长度（m），中纬度像元东西宽度（m）。"""
    if crs.is_projected:
        k = crs.linear_units_factor[1]
        dx, dy = t.a * k, -t.e * k
        if not math.isfinite(dx * dy) or min(dx, dy) <= 0:
            raise ValueError("投影单位或像元大小无效。")
        notes.append("面积与长度按投影平面计算，精确测量宜使用适合本区的投影。")
        if crs.to_epsg() == 3857:
            notes.append("Web Mercator 存在明显面积变形，请先重投影再用于定量研究。")
        return np.full(height, dx * dy / 1e6), np.full(height, dy), dx

    code = crs.to_epsg()
    if code not in (4326, 4490):
        raise ValueError("请使用 WGS84 或 CGCS2000 经纬网，或可换算为米的投影网格。")
    west, south, east, north = bounds
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("经纬度超出有效范围，请检查源图坐标。")
    a = 6378137.0
    f = 1 / (298.257223563 if code == 4326 else 298.257222101)
    e2 = f * (2 - f)
    e = math.sqrt(e2)
    phi = np.deg2rad(north + np.arange(height + 1) * t.e)
    u = np.sin(phi)
    q = 0.5 * (u / (1 - e2 * u**2) + np.arctanh(e * u) / e)
    dl = math.radians(t.a)
    area = -np.diff(q) * dl * a * a * (1 - e2) / 1e6
    mid = (phi[0] + phi[-1]) * 0.5
    dx = dl * a * math.cos(mid) / math.sqrt(1 - e2 * math.sin(mid)**2)
    # 子午线弧长沿高程行积分，避免按经纬度直接相乘或假定每个像元为 30 m。
    half = -math.radians(t.e) / 2
    dy = np.zeros(height)
    for node, weight in zip(*np.polynomial.legendre.leggauss(6)):
        lat = phi[1:] + half * (node + 1)
        dy += weight * half * a * (1 - e2) / (1 - e2 * np.sin(lat)**2)**1.5
    if not np.all(area > 0):
        raise ValueError("像元面积无效，请检查经纬度范围与分辨率。")
    notes.append(f"按 EPSG:{code} 参考椭球逐行积分，预览按样区中纬度调整比例。")
    return area, dy, dx


def _read(ds, window, p):
    if p["mode"] == "mask":
        m = ds.read(1, window=window, masked=True)
        valid = ~np.ma.getmaskarray(m) & np.isfinite(m.data)
        water = m.data == 1
        if np.any(valid & ~water & (m.data != 0)):
            raise ValueError("窗口内含 0 和 1 以外的有效值，请核对掩膜编码及 NoData 设置。")
        return water, valid

    a = ds.read([p["green"], p["ir"]], window=window, masked=True, out_dtype="float64")
    valid = ~np.ma.getmaskarray(a).any(axis=0)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        g, ir = a.data * p["scale"] + p["offset"]
        den = g + ir
        valid &= np.isfinite(den) & (g >= 0) & (ir >= 0) & (den > 0)
        water = (g - ir) / den > p["threshold"]
    return water, valid


def _classify(a, b, region, params):
    w, h = region.width, region.height
    diff = np.empty((h, w), dtype=np.uint8)
    step = max(1, 512_000 // w)
    for start in range(0, h, step):
        stripe = Window(region.col_off, region.row_off + start, w, min(h-start, step))
        early, ok1 = _read(a, stripe, params)
        late, ok2 = _read(b, stripe, params)
        dest = diff[start:start+step]
        dest[:] = early
        dest[late] += 2
        dest[~(ok1 & ok2)] = 255
    return diff


def _summary(diff, area, dy, dx, t, region, crs, bounds, params, notes):
    h, w = diff.shape
    areas = []
    counts = []
    lengths = []
    for k in range(4):
        selected = diff == k
        row = selected.sum(axis=1)
        areas.append(float(row @ area))
        counts.append(int(row.sum()))
        lengths.append(np.einsum("i,ij->j", dy, selected))
    valid = sum(counts)
    if not valid:
        raise ValueError("两期没有共同有效像元。请检查窗口、NoData、缩放及波段选择。")
    if valid != w*h:
        notes.append("缺测及无效像元在两期同时剔除，逐列交长只统计共同有效部分。")
    if params["mode"] == "index":
        notes.append("两波段先乘比例系数再加偏移；负反射率、非正分母无效。归一化差值严格大于阈值时计入水体。云、阴影应预先掩膜。")
    notes.append("逐列沿栅格纵向累加水体交长，多汊求和。斜交、离散水体和缺测会影响结果，交长与法向河宽应分开使用。")
    notes.append("分类值 0 为两期均在水体外，1 仅前期，2 仅后期，3 两期重叠，255 无效。面积差需结合影像时相及水情解释。")
    _, lost, gain, common = areas
    total = sum(lengths)
    early, late = lengths[1]+lengths[3], lengths[2]+lengths[3]
    widths = []
    for j in range(w):
        ok = total[j] > 0
        widths.append({"原图列号": region.col_off+j, "列中心X": t.c+(j+0.5)*t.a,
                       "有效长度_m": round(float(total[j]), 3),
                       "前期水长_m": round(float(early[j]), 3) if ok else None,
                       "后期水长_m": round(float(late[j]), 3) if ok else None,
                       "水长差_m": round(float(late[j]-early[j]), 3) if ok else None})
    return dict(before=lost+common, after=gain+common, lost=lost, gain=gain, common=common,
                delta=gain-lost, width=w, height=h, valid=valid, valid_area=sum(areas),
                crs=crs.to_string(), bounds=list(bounds), pixel_m=[dx, float(dy[h//2])],
                class_counts=dict(zip(("0","1","2","3","255"), counts+[w*h-valid])),
                notes=notes, widths=widths, window=[region.col_off,region.row_off,w,h],
                options=params)


def _preview(diff, dx, dy, water_pair=False):
    h, w = diff.shape
    size = min(1, 1600/max(w,h))
    ratio = dx / dy
    pw = max(1, round(w * size * min(1, ratio)))
    ph = max(1, round(h * size * min(1, 1/ratio)))
    pic = Image.fromarray(diff).resize((pw, ph), Image.Resampling.NEAREST)
    lut = np.zeros((256,4), dtype=np.uint8)
    lut[1:4,:3] = _COLOR[1:]
    lut[1:4,3] = 255
    if water_pair:
        lut[255] = (188, 198, 208, 255)
    out = io.BytesIO()
    Image.fromarray(lut[np.asarray(pic)]).save(out, format="PNG")
    return out.getvalue()


def _export(diff, meta, t, crs):
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=meta["width"], height=meta["height"],
                      dtype="uint8", count=1, nodata=255, crs=crs, transform=t,
                      compress="DEFLATE") as ds:
            ds.write(diff, 1)
            ds.write_colormap(1, dict(enumerate(_COLOR)))
            ds.set_band_description(1, "0=neither 1=before_only 2=after_only 3=both 255=nodata")
            ds.update_tags(**{k: json.dumps(meta[k]) for k in ("sha256","window","options")})
            if "water_scenes" in meta:
                ds.update_tags(water_scenes=json.dumps(meta["water_scenes"]))
        return mem.read()


def analyze(before: bytes, after: bytes, opts: dict):
    """输入两期 GeoTIFF 字节，返回统计字典、透明 PNG 和带空间参考的分类 GeoTIFF 字节。"""
    if not isinstance(opts, dict):
        raise ValueError("分析参数须为字典。")
    p = _parameters(opts)
    try:
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO",
                          PROJ_NETWORK="OFF", GDAL_CACHEMAX=64*1024**2), ExitStack() as stack:
            if (_wheel / "proj_data" / "proj.db").is_file():
                rasterio.env.set_proj_data_search_path(str(_wheel / "proj_data"))
            a = _open(stack, before, p, "前期")
            b = _open(stack, after, p, "后期")
            win = _region(a, b, opts.get("window"))
            t, bounds = a.window_transform(win), a.window_bounds(win)
            notes = []
            area, dy, dx = _metrics(a.crs, t, bounds, win.height, notes)
            diff = _classify(a, b, win, p)
            meta = _summary(diff, area, dy, dx, t, win, a.crs, bounds, p, notes)
            if p["mode"] == "mask" and not opts.get("window"):
                tags = [ds.tags() for ds in (a, b)]
                if all(d.get("rule") == "MNDWI > threshold" and d.get("product_id") for d in tags):
                    meta["water_scenes"] = [{k:d.get(k) for k in ("product_id","provider","threshold","bbox_wgs84")} for d in tags]
                    total = tags[0].get("roi_pixels", "")
                    if (total == tags[1].get("roi_pixels") and tags[0].get("bbox_wgs84") == tags[1].get("bbox_wgs84")
                            and total.isascii() and total.isdigit() and len(total) <= 8 and meta["valid"] <= int(total) <= a.width*a.height):
                        meta["roi_pixels"] = int(total)
                    notes.insert(0, "两期面积仅统计共同有效像元。识别结果含范围内其他水体，解译河道变化需核对两期水情与分类阈值。")
                    if meta["valid"] < 0.8 * meta.get("roi_pixels", a.width*a.height):
                        notes.insert(0, "共同有效率低于 80%，请优先核对云影和覆盖范围，建议换景。")
            meta["sha256"] = [hashlib.sha256(buf).hexdigest() for buf in (before,after)]
            return meta, _preview(diff, dx, float(dy.mean()), "water_scenes" in meta), _export(diff, meta, t, a.crs)
    except rasterio.errors.RasterioError as exc:
        raise ValueError("GeoTIFF 无法读取或写出，请检查文件、投影信息与波段。") from exc
