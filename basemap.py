"""同一景、同一网格的可见光底图，仅供水体判读，不修改分析掩膜。"""
import base64
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from http.client import HTTPException
import io
import re
from urllib.error import HTTPError

import geo
import hub
import numpy as np
from PIL import Image
import sentinel_cog
import water
from rasterio import Affine


_RGB = ["red", "green", "blue"]
_S2 = ("B04", "B03", "B02")
_PC = "Microsoft Planetary Computer"


def _pc_item(collection, key):
    item = hub._fetch(f"{hub.PC}/stac/v1/collections/{collection}/items/{key}", {}, _PC)
    if item["id"] != key or item["collection"] != collection:
        raise ValueError("底图目录的产品编号或集合不符。")
    return item


def _landsat(sid, bbox, grid):
    key = "_".join(hub.LANDSAT.fullmatch(sid).groups())
    item = _pc_item("landsat-c2-l2", key)
    assets, props = item["assets"], item["properties"]
    hub.check_landsat_bands(sid, {k:assets[k]["href"] for k in _RGB})
    src = Affine(*props["proj:transform"])
    epsg, t, w, h = grid
    if props["proj:epsg"] != epsg or water.grid(bbox,epsg,src) != (t,w,h):
        raise ValueError("Landsat 底图投影或网格与水体不一致。")
    raw = water._pc_window(item["collection"], key, _RGB, t, w, h, epsg)
    return raw * 0.0000275 - 0.2, (raw!=0).all(axis=0), _PC+" · Landsat C2 L2"


def _sentinel(sid, bbox, grid, pc=False):
    # B04、B03、B02 每 2×2 个 10 m 像元平均至水体掩膜使用的 20 m 网格。
    if pc:
        parts = sid.split("_")
        item = _pc_item("sentinel-2-l2a", "_".join(parts[:3]+parts[4:]))
        names = _S2
    else:
        bands = [(k,b,20) for k,b in zip(_RGB,_S2)]
        item = sentinel_cog._item(sid,bbox,bands)
        names = _RGB
    assets, props = item["assets"], item["properties"]
    baseline = sid.split("_")[3]
    baseline = baseline[1:3]+"."+baseline[3:]
    if props["s2:product_uri"] != sid+".SAFE" or props["s2:processing_baseline"] != baseline:
        raise ValueError("Sentinel-2 底图产品或处理版本不符。")
    epsg,t,w,h = grid
    src = Affine(*assets[names[0]]["proj:transform"])
    ref = src @ Affine.scale(2)
    if (int(props["proj:epsg"]) != epsg or water.grid(bbox,epsg,ref) != (t,w,h)
            or any(Affine(*assets[k]["proj:transform"]) != src or
                   assets[k]["proj:shape"] != [10980,10980] for k in names)):
        raise ValueError("Sentinel-2 可见光网格与水体不一致。")
    col,row = map(round,~ref @ (t.c,t.f))
    if col<0 or row<0 or col+w>5490 or row+h>5490:
        raise ValueError("底图范围超出 Sentinel-2 瓦片。")
    if pc:
        scale, offset = water._s2_metadata(sid,assets,baseline,tuple((k,10) for k in names))
        def read(keys):
            return water._pc_window(item["collection"],item["id"],keys,t @ Affine.scale(.5),w*2,h*2,epsg)
        # 原始数据接口单次最多 12 MiB，大窗口分波段读取。
        if w*h*24 > 11*1024**2:
            with ThreadPoolExecutor(max_workers=3) as pool:
                raw = np.concatenate(list(pool.map(read,[[k] for k in names])))
        else:
            raw = read(list(names))
        raw = raw.reshape(3,h,2,w,2)
        valid = ((raw!=0)&(raw!=65535)).all(axis=(0,2,4))
        rgb = (raw.mean(axis=(2,4)) + np.array(offset)[:,None,None]) / scale
        return rgb, valid, _PC+" · Sentinel-2 L2A"
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            tasks = [pool.submit(sentinel_cog._band,assets[k],k,limit,ref,epsg,(col,row,w,h))
                     for k,_,limit in bands]
            rgb, valid = zip(*(task.result() for task in tasks))
    except (OSError,HTTPException,geo.rasterio.errors.RasterioError) as exc:
        raise hub.CatalogUnavailable("Sentinel-2 C1 可见光分块读取失败。") from exc
    return np.stack(rgb), np.logical_and.reduce(valid), "Earth Search · Sentinel-2 C1 L2A"


@lru_cache(maxsize=6)
def _read(sid, bbox, grid):
    if sid.startswith("S2"):
        try:
            rgb,valid,provider = _sentinel(sid,bbox,grid)
        except hub.CatalogUnavailable as primary:
            try:
                rgb,valid,provider = _sentinel(sid,bbox,grid,pc=True)
            except ValueError as exc:
                if isinstance(exc.__cause__,HTTPError) and exc.__cause__.code == 404:
                    raise ValueError(f"{primary}备用源未提供同版本底图，请稍后重试或更换影像。") from None
                raise
    else:
        rgb,valid,provider = _landsat(sid,bbox,grid)
    if not valid.any():
        raise ValueError("所选范围内没有可用的可见光像元。")
    # 三个通道共用亮度范围，保留地物色差和云影，原始缺测区透明。
    upper = np.clip(np.percentile(rgb[:,valid],99.5),.18,.36)
    display = np.clip(rgb/upper,0,1)**.65
    rgba = np.empty((*valid.shape,4),np.uint8)
    rgba[:,:,:3] = np.rint(display.transpose(1,2,0)*255)
    rgba[:,:,3] = valid*255
    buf = io.BytesIO()
    Image.fromarray(rgba).save(buf,format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii"),provider


def fetch(sid, bbox, crs, affine, width, height):
    if not isinstance(sid,str) or not (hub.LANDSAT.fullmatch(sid) or hub.SENTINEL.fullmatch(sid)):
        raise ValueError("底图需要完整的 Landsat 或 Sentinel-2 产品编号。")
    if not bbox or not isinstance(bbox,(str,list,tuple)) or isinstance(bbox,str) and not bbox.strip():
        raise ValueError("请提供提取水体时的经纬度范围。")
    bbox = hub._extent(bbox)
    if not isinstance(crs,str) or not re.fullmatch(r"EPSG:32[67](?:0[1-9]|[1-5][0-9]|60)",crs):
        raise ValueError("底图需要原始 UTM 坐标系。")
    if not isinstance(affine,(tuple,list)) or len(affine)!=6:
        raise ValueError("请提供原始六参数仿射变换。")
    epsg = int(crs[5:])
    t = Affine(*(geo._number(v,"网格参数") for v in affine))
    w,h = geo._integer(width,"底图宽度"), geo._integer(height,"底图高度")
    if not (1<=w<=1024 and 1<=h<=1024 and t.a==(20 if sid.startswith("S2") else 30)):
        raise ValueError("底图尺寸或分辨率不符合水体提取网格。")
    try:
        with geo.rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO", PROJ_NETWORK="OFF"):
            if (geo._wheel / "proj_data" / "proj.db").is_file():
                geo.rasterio.env.set_proj_data_search_path(str(geo._wheel / "proj_data"))
            if water.grid(bbox,epsg,t) != (t,w,h):
                raise ValueError("研究范围与水体掩膜网格不一致。")
            png,provider = _read(sid,bbox,(epsg,t,w,h))
    except (KeyError,TypeError,IndexError,AttributeError,OverflowError,geo.rasterio.errors.RasterioError) as exc:
        raise ValueError("底图波段信息不完整，或投影与原始产品不符。") from exc
    return dict(png=png,provider=provider,sid=sid,crs=crs,affine=list(t)[:6],width=w,height=h)
