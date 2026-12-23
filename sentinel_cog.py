"""读取与 Copernicus 完整产品编号一致的 Earth Search C1 原始波段窗口。"""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
import io
import json
import math
import re
import time
from urllib.request import Request, build_opener

import geo
import hub
import numpy as np
import rasterio
from rasterio.windows import Window


_SEARCH = 'https://earth-search.aws.element84.com/v1/search'
_COLLECTION = 'sentinel-2-c1-l2a'
_ROOT = f'https://e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com/{_COLLECTION}'
# 1024 个 20 m 像元至多跨 3×3 个原始瓦片块。分波段限制累计读取量。
_BANDS = [('green', 'B03', 20), ('swir16', 'B11', 6), ('scl', 'SCL', 3)]


class _RangeFile(io.RawIOBase):
    """只允许按字节区间读取，禁止整景下载和重定向。"""

    def __init__(self, url, limit):
        self.url = url
        self.opener = build_opener(hub._NoRedirect)
        self.pos = 0
        self.remaining = limit * 1024**2
        self.requests = 0
        self.error = None
        self.deadline = time.monotonic() + 45
        with self.opener.open(Request(url, method='HEAD'), timeout=12) as resp:
            self.size = int(resp.headers['Content-Length'])
            self.etag = resp.headers.get('ETag')

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = (0, self.pos, self.size)[whence] + offset
        if self.pos < 0:
            raise ValueError('影像文件定位异常。')
        return self.pos

    def readinto(self, buf):
        # GDAL 的文件回调无法直接向调用方传递 Python 异常。
        if self.error:
            return 0
        try:
            return self._read_range(buf)
        except (ValueError, OSError, HTTPException) as exc:
            self.error = exc
            return 0

    def _read_range(self, buf):
        n = min(len(buf), self.size - self.pos)
        if n <= 0:
            return 0
        if n > self.remaining or self.requests >= 32:
            raise ValueError('影像分块读取超限，请缩小范围。')
        timeout = min(15, self.deadline - time.monotonic())
        if timeout <= 0:
            raise TimeoutError
        self.remaining -= n
        self.requests += 1
        interval = f'{self.pos}-{self.pos + n - 1}'
        req = Request(self.url, headers={'Range': 'bytes=' + interval})
        if self.etag:
            req.add_header('If-Match', self.etag)
        with self.opener.open(req, timeout=timeout) as resp:
            if resp.status != 206 or resp.headers.get('Content-Range') != f'bytes {interval}/{self.size}':
                raise ValueError('影像服务未返回指定字节范围。')
            data = resp.read(n)
        if len(data) != n:
            raise ValueError('影像分块传输不完整。')
        buf[:n] = data
        self.pos += n
        return n


def _item(sid, bbox, bands=None):
    if not isinstance(sid, str) or not hub.SENTINEL.fullmatch(sid):
        raise ValueError('请提供完整的 Sentinel-2 L2A 产品编号。')
    uri = sid + '.SAFE'
    obj = hub._fetch(_SEARCH, dict(collections=_COLLECTION, bbox=bbox, limit=2,
                      query=json.dumps({'s2:product_uri': {'eq': uri}})), 'Earth Search')
    found = [f for f in obj['features'] if f['collection'] == _COLLECTION
             and f['properties']['s2:product_uri'] == uri]
    if len(found) != 1:
        raise hub.CatalogUnavailable('Earth Search C1 未找到唯一的同版本影像，请核对范围或换景。')
    f = found[0]
    sat, _, _, _, _, tile, _ = sid.split('_')
    name = f['id']
    if not re.fullmatch(rf'{sat}_{tile}_[0-9]{{8}}T[0-9]{{6}}_L2A', name):
        raise ValueError('Earth Search 瓦片与所选产品不一致。')
    date = name.split('_')[2]
    folder = f'{_ROOT}/{int(tile[1:3])}/{tile[3]}/{tile[4:]}/{date[:4]}/{int(date[4:6])}/{name}'
    for key, band, _ in bands or _BANDS:
        if f['assets'][key]['href'] != f'{folder}/{band}.tif':
            raise ValueError('Sentinel-2 波段地址或版本不匹配。')
    return f


def _band(asset, key, limit, t, epsg, win):
    meta = asset['raster:bands'][0]
    factor = 2 if key in ('red', 'green', 'blue') else 1
    dtype = 'uint8' if key == 'scl' else 'uint16'
    scale, offset = (1, 0) if key == 'scl' else (float(meta['scale']), float(meta['offset']))
    if not (math.isfinite(scale) and scale > 0 and math.isfinite(offset) and meta['nodata'] == 0):
        raise ValueError('Sentinel-2 波段的比例、偏移或空值异常。')
    url = asset['href']
    name = url.rsplit('/', 1)[1]
    source = _RangeFile(url, limit)

    def opener(path, mode='rb'):
        if path != name or mode != 'rb':
            raise FileNotFoundError(path)
        return io.BufferedReader(source, buffer_size=32768)

    try:
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_PAM_ENABLED='NO', PROJ_NETWORK='OFF'):
            with rasterio.open(name, opener=opener, driver='GTiff', GEOREF_SOURCES='INTERNAL') as ds:
                if (ds.count != 1 or ds.dtypes[0] != dtype or ds.nodata != 0 or
                        ds.crs != rasterio.CRS.from_epsg(epsg) or ds.transform != t @ rasterio.Affine.scale(1 / factor)
                        or list(ds.shape) != asset['proj:shape'] or
                        not math.isclose(ds.scales[0], scale) or not math.isclose(ds.offsets[0], offset)):
                    raise ValueError('Sentinel-2 源波段的投影、网格或比例与目录不符。')
                raw = ds.read(1, window=Window(*(v * factor for v in win)))
    finally:
        if source.error:
            raise source.error
    if key == 'scl':
        return np.isin(raw, (4, 5, 6))
    valid = raw != 0
    if factor == 2:
        shape = (win[3], 2, win[2], 2)
        valid = valid.reshape(shape).all(axis=(1, 3))
        raw = raw.reshape(shape).mean(axis=(1, 3))
    return raw * scale + offset, valid


def read(sid, bbox):
    from water import grid
    try:
        item = _item(sid, bbox)
        epsg = int(item['properties']['proj:epsg'])
        swir = item['assets']['swir16']
        t = rasterio.Affine(*swir['proj:transform'])
        if t.a != 20:
            raise ValueError('Sentinel-2 需要 20 m 短波红外原始网格。')
        transform, width, height = grid(bbox, epsg, t)
        col, row = map(round, ~t @ (transform.c, transform.f))
        rows, cols = swir['proj:shape']
        if col < 0 or row < 0 or col + width > cols or row + height > rows:
            raise ValueError('范围超出 Sentinel-2 瓦片，请缩小到单个瓦片内。')
        win = col, row, width, height
        with ThreadPoolExecutor(max_workers=3) as pool:
            tasks = [pool.submit(_band, item['assets'][key], key, limit, t, epsg, win)
                     for key, _, limit in _BANDS]
            (green, g_ok), (swir, s_ok), clear = (task.result() for task in tasks)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError('Sentinel-2 C1 目录字段不完整。') from exc
    except (OSError, HTTPException, rasterio.errors.RasterioError) as exc:
        raise hub.CatalogUnavailable('Sentinel-2 C1 影像分块读取失败，请检查网络后重试。') from exc
    return green, swir, clear & g_ok & s_ok, transform, epsg, item['id']
