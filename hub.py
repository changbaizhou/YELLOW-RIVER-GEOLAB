"""公开目录检索、逐日水沙核算与按北京时间配流。仅检索元数据。"""
import calendar
import datetime as dt
import html
import json
import math
import re
import ssl
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from http.client import HTTPException

BBOX = (115.132, 35.397, 115.237, 35.444)
CN = dt.timezone(dt.timedelta(hours=8))
_CATALOGS = {
    "landsat": ("https://landsatlook.usgs.gov/stac-server", "landsat-c2l2-sr"),
    "sentinel": ("https://stac.dataspace.copernicus.eu/v1", "sentinel-2-l2a"),
}
_CROSSREF = "https://api.crossref.org/works"
ODATA = 'https://catalogue.dataspace.copernicus.eu/odata/v1/Products'
PC = 'https://planetarycomputer.microsoft.com/api'
LANDSAT = re.compile(r'(L(?:C0[89]|E07|T0[45])_L2S[PR]_\d{6}_\d{8})_\d{8}_(02_(?:T[12]|RT))_SR',re.ASCII)
SENTINEL = re.compile(r'S2[A-D]_MSIL2A_\d{8}T\d{6}_N\d{4}_R\d{3}_T\d{2}[A-Z]{3}_\d{8}T\d{6}',re.ASCII)
_STATION, _DATE = "站名", "日期"
_Q, _C, _S = "流量(m³/s)", "含沙量(kg/m³)", "输沙率(t/s)"
_ID, _CLOUD = "影像ID", "云量(%)"
_KEYS = {
    _STATION: [_STATION, "测站", "站点", "水文站", "station"],
    _DATE: [_DATE, "date", "测验日期", "影像日期"],
    _Q: [_Q, "流量", "日均流量", "日均流量(m³/s)", "Q", "Q(m³/s)", "q_m3s"],
    _C: [_C, "含沙量", "日均含沙量", "日均含沙量(kg/m³)", "SSC", "C", "ssc_kgm3"],
    _S: [_S, "输沙率", "日均输沙率", "日均输沙率(t/s)", "Qs", "qs_ts"],
    _ID: [_ID, "影像编号", "景号", "id", "scene_id"],
    _CLOUD: [_CLOUD, "云量", "cloud", "cloud_cover", "eo:cloud_cover"],
}
_MISSING = {"", "-", "—", "na", "n/a", "nan", "null", "缺测", "无", "-9999", "-9999.0"}


def _norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value))).lower().lstrip("\ufeff")


_NAMES = {_norm(a): k for k, values in _KEYS.items() for a in values}


def _clean(row, line):
    if not isinstance(row, dict):
        raise ValueError(f"第{line}行必须为带列名的表格行。")
    result = {}
    for key, value in row.items():
        col = _NAMES.get(_norm(key))
        if not col:
            if any(name in str(key) for name in ("流量(", "含沙量(", "输沙率(", "流量（", "含沙量（", "输沙率（")):
                raise ValueError(f"不支持列“{key}”的单位，请换成 {_Q}、{_C}、{_S}。")
            continue
        if col in result:
            raise ValueError(f"第{line}行重复列名“{col}”，请保留一列。")
        result[col] = "" if value is None else str(value).strip()
    return result


def _number(v, label, missing=False):
    s = str(v).strip().lower()
    if missing and (v is None or s in _MISSING):
        return None
    try:
        value = float(s)
    except ValueError:
        raise ValueError(f"{label}应为非负数，请核对单位和缺测符号。") from None
    if not math.isfinite(value) or value < 0 or value > 1e12:
        raise ValueError(f"{label}超出范围，请核对单位、正负号和缺测符号。")
    return value


def _day(value, label):
    if isinstance(value, dt.datetime):
        return (value.astimezone(CN) if value.tzinfo else value).date()
    if isinstance(value, dt.date):
        return value
    s = str(value).strip().replace("年", "-").replace("月", "-").replace("日", "")
    s = re.sub(r"[T ]00:00(?::00(?:\.0+)?)?$", "", s)
    try:
        return dt.datetime.strptime(s.replace("/", "-"), "%Y%m%d" if re.fullmatch(r"\d{8}", s) else "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{label}需为有效日期，如 2024-05-26。") from None


def _hydro(rows):
    grouped = defaultdict(dict)
    for line, raw in enumerate(rows, 2):
        r = _clean(raw, line)
        if _Q not in r and _S not in r:
            raise ValueError(f"水沙表需包含 {_Q} 或 {_S}。")
        station = r.get(_STATION, "")
        if not station:
            raise ValueError(f"第{line}行缺少站名。")
        date = _day(r.get(_DATE), f"第{line}行日期")
        if date in grouped[station]:
            raise ValueError(f"{station} {date} 存在重复记录。请先核对同站同日数据。")
        q, c, s = (_number(r.get(k), f"第{line}行{k}", True) for k in (_Q, _C, _S))
        estimated = s is None and q is not None and c is not None
        if estimated:
            s = q * c / 1000.0  # kg/s → t/s。两个日均量的乘积是近似值。
        grouped[station][date] = (q, s, estimated)
    return grouped


def annual(rows):
    """年总量只对完整日序列输出。空值与0分开。输入为日均量。"""
    groups = _hydro(rows)
    if not groups:
        raise ValueError("水沙表为空，请先载入逐日资料。")
    output = []
    for station, days in sorted(groups.items()):
        years = defaultdict(list)
        for day, values in days.items():
            years[day.year].append(values)
        for year, samples in sorted(years.items()):
            count = 366 if calendar.isleap(year) else 365
            flows = [q for q, _, _ in samples if q is not None]
            loads = [s for _, s, _ in samples if s is not None]
            estimated = sum(e for _, _, e in samples)
            runoff = math.fsum(flows) * 86400 / 1e8 if flows else None
            load = math.fsum(loads) * 86400 / 1e4 if loads else None
            notes = []
            if len(flows) < count:
                notes.append(f"流量缺{count-len(flows)}天")
            if len(loads) < count:
                notes.append(f"输沙缺{count-len(loads)}天")
            if estimated:
                notes.append(f"{estimated}天按日均流量×日均含沙量估算")
            output.append({
                "站名": station, "年份": year, "全年天数": count,
                "流量有效天数": len(flows), "输沙有效天数": len(loads),
                "年径流量(亿m³)": round(runoff, 9) if len(flows) == count else "",
                "年输沙量(万t)": round(load, 9) if len(loads) == count else "",
                "有效日径流量(亿m³)": round(runoff, 9) if flows else "",
                "有效日输沙量(万t)": round(load, 9) if loads else "",
                "说明": "，".join(notes) or "全年日序列齐全",
            })
    return output


def _cloud(v, label, offline=True):
    s = "" if v is None else str(v).strip().rstrip("%％")
    if not offline and s in ("-1", "-1.0"):
        return None
    number = _number(s, label, True)
    if number is not None and number > 100:
        raise ValueError(f"{label}应在0～100之间。")
    return number


def match_scenes(scenes, rows, qmin=400, qmax=600, cloud=20, station="", *, period=None):
    """北京时间同日配对，云量为整景云量；未自动推断沿程传播时间。"""
    low = _number(qmin, "流量下限")
    high = _number(qmax, "流量上限")
    maximum = _number(cloud, "最大云量")
    if low > high or maximum > 100:
        raise ValueError("流量下限应小于等于上限，最大云量取0～100。")
    groups = _hydro(rows)
    if not groups:
        raise ValueError("配流需要逐日水文记录。")
    station = str(station or "").strip()
    if not station:
        if len(groups) != 1:
            raise ValueError("水沙表包含多个测站，请指定一个配流站。")
        station = next(iter(groups))
    if station not in groups:
        raise ValueError(f"水沙表中未找到“{station}”，请核对站名。")
    if period is not None:
        first, last, month = period
        if not any(first <= day.year <= last and day.month == month and values[0] is not None
                   for day, values in groups[station].items()):
            raise ValueError(f"{station}在所选年份的 {month} 月缺少日流量，请核对时间范围或补充流量(m³/s)列。")
    result = []
    for n, raw in enumerate(scenes, 2):
        rec = _clean(raw, n)
        if not rec.get(_ID):
            raise ValueError(f"第{n}行缺少影像ID。")
        day = _day(rec.get(_DATE), f"影像表第{n}行日期")
        level = _cloud(rec.get(_CLOUD), f"影像表第{n}行云量")
        q = groups[station].get(day, (None, None, False))[0]
        reasons = []
        if q is None:
            reasons.append("同日流量缺测")
        elif not low <= q <= high:
            reasons.append("流量超出目标范围")
        if level is None:
            reasons.append("云量缺失")
        elif level > maximum:
            reasons.append("整景云量超限")
        result.append({
            _ID: rec[_ID], _DATE: day.isoformat(), "平台": raw.get("平台") or raw.get("sensor", ""),
            _CLOUD: level if level is not None else "",
            "过境时间(北京时间)": raw.get("过境时间(北京时间)") or raw.get("time_bjt", ""),
            "来源": raw.get("来源") or raw.get("source", ""),
            _STATION: station, _Q: q if q is not None else "",
            "筛选": "剔除" if reasons else "入选",
            "理由": "，".join(reasons) or "同日流量与整景云量符合条件",
        })
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check_landsat_bands(sid, assets):
    nums = (4, 3, 2) if sid.startswith('LC') else (3, 2, 1)
    for name, num in zip(('red', 'green', 'blue'), nums):
        if not urllib.parse.urlsplit(assets.get(name, '')).path.endswith(f'/{sid}_B{num}.TIF'):
            raise ValueError('镜像波段与所选产品版本不一致或不完整，已停止显示。')


class CatalogUnavailable(ValueError):
    """仅在上游服务异常时切换目录或查找本机记录。"""


def _fetch(endpoint, params, provider, timeout=15):
    query = urllib.parse.urlencode(params, safe=",:/")
    req = urllib.request.Request(endpoint + "?" + query, headers={
        "User-Agent": "YellowRiverGeoLab/1.0", "Accept": "application/json,application/geo+json"
    })
    max_size = 10 * 1024 * 1024
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as response:
            b = response.read(max_size + 1)
        if len(b) > max_size:
            raise ValueError(f"{provider}返回数据超过10 MB，请缩小条数。")
        obj = json.loads(b)
    except urllib.error.HTTPError as exc:
        msg = "请求过于频繁，请稍后再试" if exc.code == 429 else "请检查条件或稍后再试"
        error = CatalogUnavailable if exc.code in (408, 429) or exc.code >= 500 else ValueError
        raise error(f"{provider}返回 HTTP {exc.code}，{msg}。") from exc
    except (OSError, HTTPException) as exc:
        reason = getattr(exc, 'reason', exc)
        detail = ("证书验证失败" if isinstance(reason, ssl.SSLCertVerificationError) else
                  "HTTPS 连接中断" if isinstance(reason, ssl.SSLError) else
                  "请求超时" if isinstance(reason, TimeoutError) else "连接失败")
        raise CatalogUnavailable(f"{provider} {detail}。") from exc
    except (UnicodeError, json.JSONDecodeError):
        raise CatalogUnavailable(f"{provider}未返回有效JSON，请稍后重试。") from None
    if not isinstance(obj, dict):
        raise CatalogUnavailable(f"{provider}响应格式异常。")
    return obj


def _count(value):
    n = _number(value, "返回条数")
    if not n.is_integer() or not 1 <= n <= 100:
        raise ValueError("返回条数应为1～100的整数。")
    return int(n)


def _extent(bbox):
    if bbox is None or isinstance(bbox, str) and not bbox.strip():
        bbox = BBOX
    if isinstance(bbox, str):
        bbox = re.split(r"[,，\s]+", bbox.strip())
    try:
        west, south, east, north = map(float, bbox)
        if -180 <= west < east <= 180 and -90 <= south < north <= 90:
            return ",".join(str(n) for n in (west, south, east, north))
    except (TypeError, ValueError):
        pass
    raise ValueError("范围需为西、南、东、北四个经纬度，西小于东，南小于北。")


def scene_query(start, end, bbox=None, sensor="landsat", limit=50):
    key = str(sensor).strip().lower()
    if key not in _CATALOGS:
        raise ValueError("传感器仅支持 landsat 或 sentinel。")
    a, b = _day(start, "开始日期"), _day(end, "结束日期")
    if a > b or a.year < 1900:
        raise ValueError("请核对起止日期顺序及年份。")
    return key, a, b, _extent(bbox), _count(limit)


def _sentinel_odata(bbox, start, end, limit):
    w, s, e, n = bbox.split(',')
    polygon = f"POLYGON(({w} {s},{e} {s},{e} {n},{w} {n},{w} {s}))"
    obj = _fetch(ODATA, {
        "$filter": "Collection/Name eq 'SENTINEL-2' and "
                   "Attributes/OData.CSC.StringAttribute/any(att:att/Name eq 'productType' and "
                   "att/OData.CSC.StringAttribute/Value eq 'S2MSI2A') and "
                   f"ContentDate/Start ge {start} and ContentDate/Start lt {end} and "
                   f"OData.CSC.Intersects(area=geography'SRID=4326;{polygon}')",
        "$expand": "Attributes", "$select": "Name,ContentDate,Attributes",
        "$orderby": "ContentDate/Start desc", "$top": limit,
    }, "Copernicus OData", timeout=10)
    features = []
    if not isinstance(obj["value"], list):
        raise TypeError
    for product in obj["value"]:
        sid = product["Name"].removesuffix(".SAFE")
        if not SENTINEL.fullmatch(sid):
            raise ValueError
        cloud = next((x["Value"] for x in product["Attributes"] if x["Name"] == "cloudCover"), None)
        features.append({"id": sid, "properties": {
            "datetime": product["ContentDate"]["Start"], "platform": "sentinel-2" + sid[2].lower(),
            "eo:cloud_cover": round(float(cloud), 2) if cloud is not None else None,
        }})
    return {"features": features}


def _landsat_pc(params):
    fields = "id,collection,properties.datetime,properties.platform,properties.eo:cloud_cover," \
             "assets.red.href,assets.green.href,assets.blue.href,-links,-geometry"
    obj = _fetch(PC + "/stac/v1/search", dict(params, collections="landsat-c2-l2", fields=fields),
                 "Microsoft Planetary Computer", timeout=10)
    for item in obj["features"]:
        assets = {band: item["assets"][band]["href"] for band in ("red", "green", "blue")}
        sid = urllib.parse.urlsplit(assets["red"]).path.rsplit("/", 1)[-1].rsplit("_B", 1)[0]
        match = LANDSAT.fullmatch(sid)
        if not match or item["collection"] != "landsat-c2-l2" or "_".join(match.groups()) != item["id"]:
            raise ValueError
        check_landsat_bands(sid, assets)
        item["id"] = sid
        item["properties"]["platform"] = "LANDSAT_" + sid[3]
    return obj


def search_scenes(start, end, bbox=None, sensor="landsat", limit=50):
    return query_catalog(*scene_query(start, end, bbox, sensor, limit))[0]


def query_catalog(key, a, b, bbox, limit):
    """按北京时间含起止日查询整批目录。备用接口保留原产品号和官方条目地址。"""
    base, collection = _CATALOGS[key]
    def utc(d, t):
        return dt.datetime.combine(d, t, CN).astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    params = {
        "collections": collection, "bbox": bbox,
        "datetime": f"{utc(a, dt.time.min)}/{utc(b, dt.time.max)}", "limit": limit,
        "fields": "id,properties.datetime,properties.platform,properties.eo:cloud_cover,-assets,-links,-geometry",
    }
    provider = "USGS LandsatLook" if key == "landsat" else "Copernicus STAC"
    backup = "Microsoft Planetary Computer" if key == "landsat" else "Copernicus OData"
    started = time.monotonic()
    for attempt in range(2):
        try:
            data = _fetch(base + "/search", params, provider, timeout=8)
            info = dict(provider=provider, mode="retry" if attempt else "live")
            return _scene_rows(data, key, a, b, limit), info
        except CatalogUnavailable as exc:
            # 仅在连接很快中断时重试一次，避免叠加等待或反复请求限流服务。
            cause = exc.__cause__
            reason = getattr(cause, 'reason', cause)
            if not attempt and time.monotonic() - started < 2 and isinstance(reason, (OSError, HTTPException)) \
                    and not isinstance(reason, (TimeoutError, ssl.SSLCertVerificationError, urllib.error.HTTPError)):
                time.sleep(0.4)
                continue
            try:
                if key == 'sentinel':
                    data = _sentinel_odata(bbox, utc(a, dt.time.min), utc(b + dt.timedelta(days=1), dt.time.min), limit)
                else:
                    data = _landsat_pc(params)
                rows = _scene_rows(data, key, a, b, limit)
            except CatalogUnavailable as other:
                raise CatalogUnavailable(f"{exc} {other}") from other
            except (KeyError, TypeError, AttributeError, ValueError):
                raise CatalogUnavailable(f"{exc} {backup} 未返回可核对的产品。") from None
            return rows, dict(provider=backup, mode="backup", reason=str(exc))


def _scene_rows(data, key, a, b, limit):
    base, collection = _CATALOGS[key]
    result = []
    try:
        features = data["features"]
        if not isinstance(features, list):
            raise TypeError
        for scene in features[:limit]:
            meta = scene["properties"]
            utc_time = dt.datetime.fromisoformat(meta["datetime"].replace("Z", "+00:00"))
            if utc_time.tzinfo is None:
                raise ValueError
            local = utc_time.astimezone(CN)
            if not a <= local.date() <= b:
                continue
            sid = scene["id"]
            if not isinstance(sid, str) or not sid.strip():
                raise ValueError
            cl = _cloud(meta.get("eo:cloud_cover"), "整景云量", offline=False)
            result.append({
                _ID: sid, _DATE: local.date().isoformat(), "平台": meta.get("platform") or collection,
                _CLOUD: "" if cl is None else cl,
                "过境时间(北京时间)": local.strftime("%Y-%m-%d %H:%M:%S"),
                "来源": f"{base}/collections/{collection}/items/{urllib.parse.quote(sid,safe='')}",
            })
    except (KeyError, TypeError, AttributeError, ValueError):
        raise CatalogUnavailable("影像目录中缺少有效元数据，请稍后重试。") from None
    return sorted(result, key=lambda r: r["过境时间(北京时间)"], reverse=True)


def search_papers(query, limit=20):
    """按题录相关度检索 Crossref；引用数只在其索引范围内有效。"""
    q = " ".join(str(query or "").split())
    if not 1 <= len(q) <= 240:
        raise ValueError("请输入1～240个字符的文献检索词。")
    limit = _count(limit)
    data = _fetch(_CROSSREF, {
        "query.bibliographic": q, "rows": limit,
        "select": "title,DOI,author,published,container-title,is-referenced-by-count",
    }, "Crossref")
    def first(record, field):
        value = (record.get(field) or [""])[0]
        return html.unescape(re.sub("<[^>]*>", "", str(value))).strip()
    result = []
    try:
        items = data["message"]["items"]
        if not isinstance(items, list):
            raise TypeError
        for item in items[:limit]:
            doi = str(item.get("DOI") or "").strip()
            authors = [au.get("name") or " ".join(filter(None,(au.get("given"),au.get("family"))))
                       for au in item.get("author") or []]
            parts = (item.get("published") or {}).get("date-parts")
            result.append({
                "题名": first(item, "title"), "作者": "、".join(filter(None, authors)),
                "年份": parts[0][0] if parts and parts[0] else "",
                "期刊": first(item, "container-title"), "DOI": doi,
                "被引次数": item.get("is-referenced-by-count", ""),
                "来源": "https://doi.org/" + urllib.parse.quote(doi, safe="/") if doi else "",
            })
    except (KeyError, TypeError, AttributeError):
        raise ValueError("Crossref元数据格式有误，请稍后重试。") from None
    return result
