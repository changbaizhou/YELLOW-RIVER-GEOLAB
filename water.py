"""按目录产品号提取小范围 MNDWI 水体掩膜。"""
import io
import math
from http.client import HTTPException
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener
from urllib.error import HTTPError
from xml.etree.ElementTree import ParseError

from defusedxml.ElementTree import fromstring

import geo
import hub
import numpy as np
from PIL import Image
from rasterio import Affine
from rasterio.io import MemoryFile
from rasterio.warp import transform_bounds


def grid(bbox, epsg, transform):
    """将经纬度矩形的投影外包范围向外对齐到源像元。"""
    t = transform
    if not (32601 <= epsg <= 32660 or 32701 <= epsg <= 32760) or t.a not in (20, 30) or t.e != -t.a or t.b or t.d:
        raise ValueError("需要北向上的 20 m 或 30 m UTM 原始网格。")
    bounds = [float(x) for x in bbox.split(",")]
    left, bottom, right, top = transform_bounds(4326, epsg, *bounds)
    if not all(map(math.isfinite, (left, bottom, right, top))):
        raise ValueError("研究范围与产品投影不匹配。")
    x, y = ~t @ (left, top)
    x2, y2 = ~t @ (right, bottom)
    col, row = math.floor(x), math.floor(y)
    width, height = math.ceil(x2) - col, math.ceil(y2) - row
    if not (1 <= width <= 1024 and 1 <= height <= 1024):
        raise ValueError("单景提取每边最多 1024 像元。请缩小经纬度范围，按河段分开处理。")
    return t @ Affine.translation(col, row), width, height


def _landsat(sid, bbox):
    key = "_".join(hub.LANDSAT.fullmatch(sid).groups())
    source = "Microsoft Planetary Computer"
    item = hub._fetch(f"{hub.PC}/stac/v1/collections/landsat-c2-l2/items/{key}", {}, source)
    if item.get("id") != key or item.get("collection") != "landsat-c2-l2":
        raise ValueError("Landsat 产品编号与原始数据不符。")
    bands = ["green", "swir16", "qa_pixel", "qa_radsat"]
    assets = item["assets"]
    numbers = (3, 6) if sid.startswith("LC") else (2, 5)
    suffix = [f"SR_B{n}" for n in numbers] + ["QA_PIXEL", "QA_RADSAT"]
    for name, ending in zip(bands, suffix):
        path = urlsplit(assets[name]["href"]).path
        if not path.endswith(f"/{sid.removesuffix('_SR')}_{ending}.TIF"):
            raise ValueError("原始波段与所选 Landsat 处理版本不匹配。")
    props = item["properties"]
    epsg = props["proj:epsg"]
    t, width, height = grid(bbox, epsg, Affine(*props["proj:transform"]))
    if t.a != 30:
        raise ValueError("Landsat 产品网格异常。")
    green, swir, qa, sat = _pc_window("landsat-c2-l2", key, bands, t, width, height, epsg)
    valid = ((qa & 63) == 0) & (sat == 0) & (green != 0) & (swir != 0)
    return green * 0.0000275 - 0.2, swir * 0.0000275 - 0.2, valid, t, epsg, key


def _pc_window(collection, key, bands, t, width, height, epsg):
    left, top = t @ (0, 0)
    right, bottom = t @ (width, height)
    region = ",".join(str(x) for x in (left, bottom, right, top))
    crs = f"EPSG:{epsg}"
    params = dict(collection=collection, item=key, assets=bands, width=width, height=height,
                  dst_crs=crs, coord_crs=crs, resampling="nearest", return_mask="false")
    url = f"{hub.PC}/data/v1/item/bbox/{region}.tif?" + urlencode(params, doseq=True)
    req = Request(url, headers={"User-Agent": "YellowRiverGeoLab/1.3"})
    cap = 12 * 1024 * 1024
    try:
        with build_opener(hub._NoRedirect).open(req, timeout=35) as response:
            buf = response.read(cap + 1)
    except HTTPError as exc:
        raise ValueError(f"原始波段服务返回 HTTP {exc.code}，请核对影像覆盖范围或稍后重试。") from exc
    except (OSError, HTTPException) as exc:
        raise ValueError("原始波段连接中断，请稍后重试。") from exc
    if len(buf) > cap or buf[:4] not in geo._TIF_HEADERS:
        raise ValueError("原始波段服务响应异常。")
    with MemoryFile(buf) as mem, mem.open(driver="GTiff", GEOREF_SOURCES="INTERNAL") as ds:
        if (ds.shape != (height, width) or ds.crs != crs or not ds.transform.almost_equals(t)
                or ds.dtypes != ("uint16",) * len(bands)):
            raise ValueError("返回的波段或地理网格不符合所选区域。")
        return ds.read()


def _s2_metadata(sid, assets, baseline, bands=(("B03",10),("B11",20),("SCL",20))):
    # 微软 COG 条目缺少缩放参数，读取同产品 SAFE 元数据，临时签名仅用于本次读取。
    _, _, stamp, _, _, tile, _ = sid.split("_")
    root = ("https://sentinel2l2a01.blob.core.windows.net/sentinel2-l2/"
            f"{tile[1:3]}/{tile[3]}/{tile[4:]}/{stamp[:4]}/{stamp[4:6]}/{stamp[6:8]}/{sid}.SAFE/")
    meta = root+"MTD_MSIL2A.xml"
    if assets["product-metadata"]["href"] != meta:
        raise ValueError("Sentinel-2 产品元数据版本不符。")
    signed = hub._fetch(hub.PC+"/sas/v1/sign", {"href":meta}, "Microsoft Planetary Computer")["href"]
    if not signed.startswith(meta+"?"):
        raise ValueError("Sentinel-2 元数据地址与产品不一致。")
    try:
        with build_opener(hub._NoRedirect).open(signed, timeout=12) as resp:
            raw = resp.read(1024**2+1)
        if len(raw) > 1024**2:
            raise ValueError
        doc = fromstring(raw, forbid_dtd=True)
    except (OSError, HTTPException, ParseError, ValueError):
        raise ValueError("未能核对 Sentinel-2 原始产品元数据。") from None
    if (doc.findtext(".//{*}PRODUCT_URI") != sid+".SAFE"
            or doc.findtext(".//{*}PROCESSING_BASELINE") != baseline):
        raise ValueError("Sentinel-2 产品或处理基线不符。")
    images = {e.text for e in doc.findall(".//{*}IMAGE_FILE")}
    for band, size in bands:
        href = assets[band]["href"]
        suffix = f"/IMG_DATA/R{size}m/{tile}_{stamp}_{band}_{size}m.tif"
        if not (href.startswith(root+"GRANULE/") and href.endswith(suffix) and href[len(root):-4] in images):
            raise ValueError("Sentinel-2 波段路径与产品元数据不符。")
    # SAFE 索引 1、2、3、11 对应 B02、B03、B04、B11。缺少偏移记录时不推测。
    scale = float(doc.findtext(".//{*}BOA_QUANTIFICATION_VALUE", "nan"))
    indices = {"B02":1, "B03":2, "B04":3, "B11":11}
    offsets = [float(doc.findtext(f".//{{*}}BOA_ADD_OFFSET[@band_id='{indices[k]}']", "nan"))
               for k,_ in bands if k != "SCL"]
    if not math.isfinite(scale) or scale <= 0 or not all(map(math.isfinite, offsets)):
        raise ValueError("Sentinel-2 量化值或波段偏移无法核实。")
    return scale, offsets


def _sentinel_pc(sid, bbox):
    # PC 条目编号省去处理基线。先核对版本、网格和辐射参数，再读三个原始波段。
    parts = sid.split("_")
    key = "_".join(parts[:3]+parts[4:])
    baseline = parts[3][1:3]+"."+parts[3][3:]
    collection = "sentinel-2-l2a"
    try:
        item = hub._fetch(f"{hub.PC}/stac/v1/collections/{collection}/items/{key}", {}, "Microsoft Planetary Computer")
    except ValueError as exc:
        if isinstance(exc.__cause__,HTTPError) and exc.__cause__.code == 404:
            raise ValueError("两个影像源均未取得同一完整版本，请更换候选景。") from None
        raise
    props, assets = item["properties"], item["assets"]
    if (item["id"] != key or item["collection"] != collection or props["s2:product_uri"] != sid+".SAFE"
            or props["s2:processing_baseline"] != baseline):
        raise ValueError("微软目录的 Sentinel-2 产品版本与所选影像不符。")
    epsg = props["proj:epsg"]
    src = Affine(*assets["B11"]["proj:transform"])
    if src.a != 20:
        raise ValueError("Sentinel-2 需要 20 m 短波红外原始网格。")
    for band, factor in (("B03",2),("B11",1),("SCL",1)):
        asset = assets[band]
        if (asset["proj:shape"] != [5490*factor]*2
                or Affine(*asset["proj:transform"]) != src @ Affine.scale(1/factor)):
            raise ValueError("Sentinel-2 目录波段网格不一致。")
    t,w,h = grid(bbox,epsg,src)
    col,row = ~src @ (t.c,t.f)
    if col < 0 or row < 0 or col+w > 5490 or row+h > 5490:
        raise ValueError("范围超出 Sentinel-2 瓦片，请缩小到单个瓦片内。")
    scale, (g_offset, s_offset) = _s2_metadata(sid, assets, baseline)
    swir, scl = _pc_window(collection, key, ["B11","SCL"], t, w, h, epsg)
    green, = _pc_window(collection, key, ["B03"], t @ Affine.scale(.5), 2*w, 2*h, epsg)
    green = green.reshape(h,2,w,2)
    valid = np.isin(scl,(4,5,6)) & (swir != 0) & (swir != 65535)
    valid &= ((green != 0) & (green != 65535)).all(axis=(1,3))
    return (green.mean(axis=(1,3))+g_offset)/scale, (swir.astype(float)+s_offset)/scale, valid, t, epsg, key


def _footprint(bbox, epsg, t, shape):
    # 在原网格上按像元中心裁剪，排除投影后外包矩形的边角。
    from rasterio.features import geometry_mask
    from rasterio.warp import transform
    w, s, e, n = map(float, bbox.split(","))
    corners = [(w, s), (e, s), (e, n), (w, n), (w, s)]
    ring = np.concatenate([np.linspace(a, b, 17) for a, b in zip(corners, corners[1:])])
    x, y = transform(4326, epsg, ring[:, 0], ring[:, 1])
    polygon = {"type": "Polygon", "coordinates": [list(zip(x, y))]}
    return geometry_mask([polygon], shape, t, invert=True)


def classify(green, swir, clear, threshold):
    den = green + swir
    valid = clear & np.isfinite(den) & (green >= 0) & (swir >= 0) & (den > 0)
    if not valid.any():
        raise ValueError("范围内无有效像元，请检查影像覆盖、云影或更换日期。")
    mask = np.full(den.shape, 255, dtype="uint8")
    mask[valid] = (green[valid] - swir[valid]) / den[valid] > threshold
    return mask


def extract(sid, bbox, threshold):
    if not (hub.LANDSAT.fullmatch(sid) or hub.SENTINEL.fullmatch(sid)):
        raise ValueError("请从影像清单选择完整的 Landsat 或 Sentinel-2 产品编号。")
    if not bbox:
        raise ValueError("请填写提取范围。")
    bbox = hub._extent(bbox)
    threshold = geo._number(threshold, "MNDWI 阈值")
    if not -1 <= threshold <= 1:
        raise ValueError("MNDWI 阈值应在 −1 至 1 之间。")
    if sid.startswith("S2"):
        from sentinel_cog import read
        provider = "Earth Search · Sentinel-2 C1 L2A"
        quality = "SCL 4/5/6 · B03 2×2 平均 · B11"
    else:
        read = _landsat
        provider = "Microsoft Planetary Computer · Landsat C2 L2"
        quality = "QA_PIXEL 0–5 位清零 · QA_RADSAT = 0"
    try:
        with geo.rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO", PROJ_NETWORK="OFF"):
            if (geo._wheel / "proj_data" / "proj.db").is_file():
                geo.rasterio.env.set_proj_data_search_path(str(geo._wheel / "proj_data"))
            try:
                green, swir, clear, t, epsg, item = read(sid, bbox)
            except hub.CatalogUnavailable:
                if not sid.startswith("S2"):
                    raise
                green, swir, clear, t, epsg, item = _sentinel_pc(sid, bbox)
                provider = "Microsoft Planetary Computer · Sentinel-2 L2A"
            inside = _footprint(bbox, epsg, t, clear.shape)
            mask = classify(green, swir, clear & inside, threshold)
    except (geo.rasterio.errors.RasterioError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("原始影像或投影信息异常，请更换影像或缩小范围。") from exc
    height, width = mask.shape
    crs = f"EPSG:{epsg}"
    palette = {0:(231, 225, 205), 1:(8, 99, 145), 255:(188, 198, 208)}
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", count=1, width=width, height=height, transform=t,
                      crs=crs, dtype="uint8", nodata=255, compress="DEFLATE") as ds:
            ds.write(mask, 1)
            ds.set_band_description(1, "MNDWI: 0=nonwater 1=water 255=nodata")
            ds.write_colormap(1, palette)
            ds.update_tags(product_id=sid, item_id=item, provider=provider, bbox_wgs84=bbox,
                           rule="MNDWI > threshold", threshold=str(threshold), quality=quality,
                           roi_pixels=str(int(inside.sum())))
        tif = mem.read()
    colors = np.zeros((256, 3), np.uint8)
    for value, color in palette.items():
        colors[value] = color
    png = io.BytesIO()
    Image.fromarray(colors[mask]).save(png, format="PNG")
    count = int((mask == 1).sum())
    stats = dict(sid=sid, item=item, provider=provider, bbox=bbox, threshold=threshold, quality=quality,
                 crs=crs, pixel=t.a, width=width, height=height, transform=list(t)[:6], total=int(inside.sum()),
                 valid=int((mask != 255).sum()), water=count, area=count * t.a**2 / 1e6)
    return stats, png.getvalue(), tif
