"""流域图测线：保留起终点顺序，同编号跨年仅保留一份相同几何。"""
import json
import math
import re

import geo
from rasterio.warp import transform


_XY = ("起点X", "起点Y", "终点X", "终点Y")
_REMOTE = {"normal_id", "base_year", "water_m", "center_m", "水面总交长_m", "中心线位移_m", "前期交长_m",
           "左岸参考距离_m", "右岸参考距离_m"}
_UTM = {str(32600 + zone) for zone in range(46,52)}
_DEMO = re.compile(r"模拟|示意|演示|示例|虚拟|(?<![a-z])(demo|synthetic|virtual|simulated)(?![a-z])", re.I)


def _code(crs):
    code = str(crs).strip().upper().removeprefix("EPSG:")
    if code not in _UTM and code not in ("4326","4490"):
        raise ValueError("坐标系请选择 EPSG:4326、4490 或 WGS84 UTM 北半球 46～51 区。")
    return code


def _geojson(data):
    try:
        doc = json.loads(data)
    except (ValueError,RecursionError) as exc:
        raise ValueError("GeoJSON 解析失败，请检查编码与文件内容。") from exc
    if (not isinstance(doc,dict) or doc.get("type")!="FeatureCollection"
            or not isinstance(doc.get("features"),list)):
        raise ValueError("GeoJSON 应为包含测线的 FeatureCollection。")
    crs = doc.get("crs")
    if crs is not None:
        props = crs.get("properties") if isinstance(crs,dict) else None
        if not isinstance(props,dict) or props.get("name") not in (
                "EPSG:4326","urn:ogc:def:crs:EPSG::4326","urn:ogc:def:crs:OGC:1.3:CRS84"):
            raise ValueError("请将 GeoJSON 转为 WGS84 经纬度坐标。")
    for i,f in enumerate(doc["features"],1):
        g = f.get("geometry") if isinstance(f,dict) else None
        if not isinstance(g,dict) or f.get("type")!="Feature" or g.get("type")!="LineString":
            raise ValueError(f"第 {i} 个要素应为 LineString 线。")
        props = f.get("properties")
        if props is None:
            props = {}
        if not isinstance(props,dict):
            raise ValueError(f"第 {i} 个要素的属性格式无效。")
        sid = next((props[k] for k in ("断面编号","line_id","normal_id","id")
                    if props.get(k) not in (None,"")), f.get("id"))
        yield sid, props, g.get("coordinates")


def _table(rows,code):
    if not isinstance(rows,list):
        raise ValueError("请提供测线表。")
    for i,row in enumerate(rows,1):
        if not isinstance(row,dict) or any(k not in row for k in ("断面编号",*_XY)):
            raise ValueError("测线表需要断面编号、起点X、起点Y、终点X、终点Y。")
        if row.get("坐标系") and _code(row["坐标系"])!=code:
            raise ValueError(f"测线第 {i} 条坐标系与所选投影不一致。")
        x,y,u,v = (geo._number(row[k],f"测线第 {i} 条的{k}") for k in _XY)
        if code in _UTM and not (0<x<1e6 and 0<u<1e6 and 0<y<1e7 and 0<v<1e7):
            raise ValueError(f"测线第 {i} 条超出 UTM 坐标范围，请检查分区与单位。")
        if code in ("4326","4490") and not (93<=x<=122 and 93<=u<=122 and 30<=y<=44 and 30<=v<=44):
            raise ValueError(f"测线第 {i} 条超出黄河流域地图范围，请检查坐标系和经纬顺序。")
        yield row["断面编号"],row,[[x,y],[u,v]]


def _simulated(props):
    return (str(props.get("demo","")).lower().strip() in ("1","1.0","true","是")
            or "模拟" in str(props.get("模拟标识","")) or "模拟" in str(props.get("水文来源","")))


def _lines(records,code,kind):
    unique = {}
    count = 0
    for i,(sid,props,points) in enumerate(records,1):
        if (type(sid) not in (str,int,float) or type(sid) is float and not math.isfinite(sid)
                or not 1<=len(str(sid).strip())<=128 or not str(sid).strip().isprintable()):
            raise ValueError(f"第 {i} 条测线需要 1～128 个字符的有效编号。")
        sid = str(sid).strip()
        if kind=="project" and _simulated(props):
            raise ValueError("含模拟数据的记录不能作为项目测线来源。")
        if kind=="measured" and (_simulated(props) or _REMOTE.intersection(props)
                or _DEMO.search(sid) or any(_DEMO.search(str(props.get(k,"")))
                    for k in ("来源","类型","source","kind","type"))):
            raise ValueError(f"测线 {sid} 含模拟、示意或遥感分析标记，请勿作为实测断面导入。")
        if not isinstance(points,list) or len(points)<2:
            raise ValueError(f"测线 {sid} 至少需要两个坐标点。")
        if len(points)>50000 or (sid not in unique and (len(unique)>=2000 or count+len(points)>50000)):
            raise ValueError("每层最多 2,000 条唯一测线、50,000 个顶点，请分批导入。")
        xy = []
        for p in points:
            if (not isinstance(p,list) or len(p) not in (2,3)
                    or any(type(v) not in (float,int) or not -1e9<=v<=1e9 for v in p)):
                raise ValueError(f"测线 {sid} 顶点无效，请使用数值坐标。")
            xy.append(p[:2])
        if sid in unique:
            if unique[sid]!=xy:
                raise ValueError(f"测线 {sid} 同编号的坐标或方向不一致，请分期导入或核对编号。")
            continue
        unique[sid] = xy
        count += len(xy)
    if not unique:
        raise ValueError("没有可定位的测线。")

    # 同一图层批量投影，仅保留地图定位所需的经纬度。
    x,y = zip(*(p for pts in unique.values() for p in pts))
    if code!="4326":
        try:
            with geo.rasterio.Env(PROJ_NETWORK="OFF"):
                if (geo._wheel / "proj_data" / "proj.db").is_file():
                    geo.rasterio.env.set_proj_data_search_path(str(geo._wheel / "proj_data"))
                x,y = transform(int(code),4326,x,y)
        except geo.rasterio.errors.RasterioError as exc:
            raise ValueError("测线坐标转换失败，请核对原始投影。") from exc
    it = iter(zip(x,y))
    result = []
    for sid,points in unique.items():
        coords = []
        for _ in points:
            lon,lat = next(it)
            if not (93<=lon<=122 and 30<=lat<=44):
                raise ValueError(f"测线 {sid} 超出黄河流域地图范围，请核对坐标系和经纬顺序。")
            coords.append([round(lon,8),round(lat,8)])
        if coords[0]==coords[-1]:
            raise ValueError(f"测线 {sid} 起终点重合，请检查端点。")
        result.append(dict(id=sid,coords=coords))
    return result


def import_lines(data: bytes, name: str, rows, crs: str, kind: str, evidence: str) -> list[dict]:
    """经纬度 GeoJSON 或 app.table 解析的端点表。实测线要求提供原始资料来源。"""
    if kind not in ("measured","virtual"):
        raise ValueError("请选择实测大断面或遥感虚拟测线。")
    if kind=="measured":
        if not isinstance(evidence,str) or not evidence.strip():
            raise ValueError("导入实测大断面需填写测线来源。")
        if _DEMO.search(evidence) or _DEMO.search(name):
            raise ValueError("模拟、示意和虚拟测线不能归为实测断面。")
    if name.lower().endswith((".geojson",".json")):
        return _lines(_geojson(data),"4326",kind)
    if not name.lower().endswith((".csv",".tsv",".xlsx")):
        raise ValueError("请选择 CSV、TSV、XLSX 或 GeoJSON 测线文件。")
    code = _code(crs)
    return _lines(_table(rows,code),code,kind)


def project_lines(result: dict) -> list[dict]:
    """从已保存的多年河宽或平面迁移记录中读取同一投影的固定测线。"""
    try:
        meta = result["meta"]
        if any(_simulated(x) for x in (result,meta,meta.get("parameters",{}))):
            raise ValueError("含模拟数据的记录不能作为项目测线来源。")
        if meta["op"]=="series":
            frames,rows = result["frames"],result["fixed"]
        elif meta["op"]=="migration":
            frames,rows = [result["first"],result["last"]],result["rows"]
        else:
            raise ValueError("请选择多年河宽或平面迁移记录。")
        codes = {_code(f["crs"]) for f in frames}
        if len(codes)!=1 or not codes.issubset(_UTM):
            raise ValueError("项目测线需要完整且一致的 UTM 投影。")
        code = codes.pop()
        return _lines(_table(rows,code),code,"project")
    except (KeyError,TypeError,AttributeError) as exc:
        raise ValueError("项目测线或影像投影信息不完整，请核对记录。") from exc
