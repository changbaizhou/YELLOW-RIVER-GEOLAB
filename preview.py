"""逐景浏览。只用经过验证的产品编号构造请求，禁止使用外部表格提供的任意地址。"""
import base64
import io
import json
import re
from functools import lru_cache
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from PIL import Image

import hub
from hub import LANDSAT, SENTINEL, PC, _CATALOGS, _NoRedirect

ASSET = re.compile(r'/odata/v1/Assets\(([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\)/\$value',re.I)
CDSE = ('download.dataspace.copernicus.eu','zipper.dataspace.copernicus.eu')
LIMIT = 6*1024*1024

def _read(url,limit):
    req=Request(url,headers={'User-Agent':'YellowRiverGeoLab/1.1'})
    try:
        with build_opener(_NoRedirect).open(req,timeout=12) as r:
            buf=r.read(limit+1)
    except HTTPError as exc:
        reason={401:'服务要求登录',403:'服务拒绝访问',404:'该景暂无预览',429:'请求频繁，请稍后再试'}.get(exc.code,'预览服务暂不可用')
        error=hub.CatalogUnavailable if exc.code in (408,429) or exc.code>=500 else ValueError
        raise error(f'{reason}（HTTP {exc.code}）。') from None
    except (OSError,HTTPException) as exc:
        raise hub.CatalogUnavailable('影像预览服务连接失败或超时，请检查网络后重试。') from exc
    if len(buf)>limit:
        raise ValueError('预览响应过大，请前往官方目录。')
    return buf

def _assets(url,expected):
    try:
        item=json.loads(_read(url,2*1024*1024))
        if not isinstance(item,dict) or item.get('id')!=expected:
            raise ValueError('目录中的产品编号与所选景不符，已停止显示。')
        return {k:v.get('href','') for k,v in item['assets'].items() if isinstance(v,dict) and isinstance(v.get('href'),str)}
    except (AttributeError,KeyError,TypeError,json.JSONDecodeError,UnicodeError) as exc:
        raise ValueError('未读到有效的产品目录，请稍后重试。') from exc

def _image(url):
    buf=_read(url,LIMIT)
    try:
        with Image.open(io.BytesIO(buf),formats=['PNG','JPEG']) as pic:
            w,h=pic.size
            if not (32<=w<=4096 and 32<=h<=4096):
                raise ValueError('预览尺寸异常，请前往官方目录。')
            fmt=pic.format
            pic.verify()
        with Image.open(io.BytesIO(buf),formats=[fmt]) as pic:
            pic.load()
    except (OSError,Image.DecompressionBombError,SyntaxError) as exc:
        raise ValueError('服务未返回可显示的图像，请重试或打开官方目录。') from exc
    return dict(width=w,height=h,mime=Image.MIME[fmt],image=base64.b64encode(buf).decode('ascii'))

def _landsat(sid,match):
    key='_'.join(match.groups())
    assets=_assets(f'{PC}/stac/v1/collections/landsat-c2-l2/items/{key}',key)
    # 镜像 ID 缺处理日期，逐个核对 RGB 三个波段的 USGS 完整产品名。
    rgb=['red','green','blue']
    hub.check_landsat_bands(sid,assets)
    query=urlencode({'collection':'landsat-c2-l2','item':key,'assets':rgb,
                     'color_formula':'gamma RGB 2.7, saturation 1.5, sigmoidal RGB 15 0.55'},doseq=True)
    url=f'{PC}/data/v1/item/preview.png?{query}'
    return dict(_image(url),provider='Microsoft Planetary Computer',kind='Landsat 地表反射率 · RGB 合成',url=url)

def _odata_thumbnail(sid):
    name=sid+'.SAFE'
    params={'$filter':f"Name eq '{name}'",'$expand':'Assets','$top':2}
    rows=hub._fetch(hub.ODATA,params,'Copernicus OData',timeout=12).get('value')
    if not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict) or rows[0].get('Name')!=name:
        raise ValueError('备用目录未找到唯一同名产品，已停止显示。')
    assets=rows[0].get('Assets')
    if isinstance(assets,list):
        for asset in assets:
            if isinstance(asset,dict) and asset.get('Type')=='QUICKLOOK':
                return f"/odata/v1/Assets({asset.get('Id')})/$value"
    raise ValueError('该产品未提供可用的 Copernicus 缩略图。')

def _sentinel(sid):
    base,collection=_CATALOGS['sentinel']
    try:
        assets=_assets(f'{base}/collections/{collection}/items/{sid}',sid)
    except hub.CatalogUnavailable:
        path=_odata_thumbnail(sid)
    else:
        path=urlsplit(assets.get('thumbnail','')).path
    match=ASSET.fullmatch(path)
    if not match:
        raise ValueError('该产品未提供可用的 Copernicus 缩略图。')
    for host in CDSE:
        url=f'https://{host}/odata/v1/Assets({match[1]})/$value'
        try: result=_image(url)
        except ValueError:
            if host==CDSE[-1]:raise
        else:
            return dict(result,provider='Copernicus Data Space',kind='Sentinel-2 L2A · 官方缩略图',url=url)

@lru_cache(maxsize=8)
def preview(sid):
    """只在本次运行中缓存最近的成功预览。"""
    m=LANDSAT.fullmatch(sid)
    if m: result=_landsat(sid,m)
    elif SENTINEL.fullmatch(sid): result=_sentinel(sid)
    else: raise ValueError('请使用平台目录中的完整 Landsat 或 Sentinel-2 产品编号。')
    return dict(result,sid=sid)
