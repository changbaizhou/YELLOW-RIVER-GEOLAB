"""按多年河宽成果的原固定线，比较指定两期并追踪各年相对前期的位移。"""
from datetime import date
from hashlib import sha256
from statistics import median

import geo
import migration_export
import migration_geometry
import series_export
import water_validation
from rasterio.io import MemoryFile


def source_info(series):
    if series.get("meta",{}).get("op") != "series" or not 2 <= len(series.get("frames",[])) <= 60:
        raise ValueError("请选择至少有两期测宽结果的多年河宽记录。")
    if not series.get("fixed"):
        raise ValueError("记录中缺少固定测线，请调整样区或年份后重新测宽。")
    dates = [f["date"] for f in series["frames"]]
    if dates != sorted(dates) or len({d[:4] for d in dates}) != len(dates):
        raise ValueError("多年河宽记录须逐年排序，每年限一景。")
    return dict(dates=dates,base=series["fixed"][0]["基年"],demo=bool(series.get("demo")),
                sensor=series["meta"]["parameters"].get("sensor"),time=series["meta"]["time"])


def _frame(f, row):
    raw, bounds = series_export._mask(f)
    if (sha256(raw).hexdigest()!=row["掩膜SHA256"] or f["sid"]!=row["影像ID"]
            or f["date"]!=row["日期"]):
        raise ValueError(f"{f['year']} 年影像编号、日期或掩膜校验失败。")
    with MemoryFile(raw) as mem, mem.open(driver="GTiff",GEOREF_SOURCES="INTERNAL") as ds:
        if (list(ds.transform)[:6]!=f["affine"] or ds.shape!=(f["height"],f["width"])
                or ds.transform.a!=f["pixel"]):
            raise ValueError("掩膜与中心线的网格信息不一致。")
        center = f["axis"]["center"]
        if not 2<=len(center)<=60000 or not all(bounds.left<=x<=bounds.right and
                bounds.bottom<=y<=bounds.top for x,y in center):
            raise ValueError("中心线缺失或超出影像范围。")
        return dict(f,mask=ds.read(1),transform=ds.transform)


def _display(f):
    return dict({k:f[k] for k in ("year","date","sid","crs","pixel","affine","width","height","provider")},
                center=f["axis"]["center"])


def _summary(first, last, pair, info):
    lines = pair["rows"]
    clean = [r for r in lines if r["质量标记"]=="完整覆盖"]
    measured = sum(r["中心线位移_m"] is not None for r in lines)
    record = {"年份":last["year"],"前期日期":first["date"],"后期日期":last["date"],
              "间隔天数":(date.fromisoformat(last["date"])-date.fromisoformat(first["date"])).days,
              "主统计线数":len(clean),"待复核线数":measured-len(clean),"不可测线数":len(lines)-measured}
    for feature in ("中心线","左岸","右岸"):
        for key,unit in (("位移","_m"),("速率","_m年")):
            field = feature+key
            record[field+"中位数"+unit] = round(median(r[field+unit] for r in clean),3) if clean else None
    record["中心线绝对位移中位数_m"] = round(median(abs(r["中心线位移_m"]) for r in clean),3) if clean else None
    record["弯曲度起止测线"] = "—".join(pair["limits"])
    for i,label in enumerate(("前期","后期")):
        record[label+"弯曲度"] = pair["sinuosity"][i]
        record[label+"路径长_m"] = pair["span"][i] if pair["span"] else None
        record[label+"弦长_m"] = pair["chord"][i] if pair["chord"] else None
    record["水文来源"] = info["水文来源"]
    record["后期影像ID"] = last["sid"]
    return record


def _compute(series, opts, meta):
    info = source_info(series)
    start,end = (geo._integer(opts.get(k),label) for k,label in (("start","前期年份"),("end","后期年份")))
    frames = {f["year"]:f for f in series["frames"]}
    if start>=end or start not in frames or end not in frames:
        raise ValueError("请从有效年份选择前、后两期，后期须晚于前期。")
    direction = opts.get("downstream")
    if direction not in ("east","west","north","south"):
        raise ValueError("请指定河段的下游方向。")
    by_year = {row["年份"]:row for row in series["rows"]}
    lines = [r for r in series["fixed"] if r["年份"]==start]
    if not 1<=len(lines)<=3000 or any(r["基年"]!=info["base"] for r in lines):
        raise ValueError("原记录中的固定测线基准不一致或缺失。")
    first = _frame(frames[start],by_year[start])
    trend,track,inputs = [],[],[]
    for y,f in frames.items():
        if not start<=y<=end:
            continue
        item = by_year[y]
        inputs.append({k:item.get(k,"") for k in ("日期","影像ID","掩膜SHA256","水文来源","站名","流量(m³/s)","复核")})
        if y==start:
            continue
        last = _frame(f,item)
        if first["transform"]!=last["transform"] or first["crs"]!=last["crs"]:
            raise ValueError(f"{y} 年与前期投影或网格不一致，无法按固定测线比较。")
        pair = migration_geometry.compare(first,last,lines,direction)
        summary = _summary(first,last,pair,item)
        trend.append(summary.copy())
        for line in pair["rows"]:
            track.append({"年份":y,"前期日期":first["date"],"后期日期":last["date"],
                          **{k:v for k,v in line.items() if k.endswith(("_m","_m年")) or k in ("断面编号","质量标记")}})
    if len(trend)==1:
        trend,track = [],[]
    change = migration_export.change(first,last)
    a = change["area"]
    summary.update({"共同有效面积_km2":a["valid"],"仅前期水面_km2":a["loss"],"仅后期水面_km2":a["gain"],
                    "重叠水面_km2":a["stable"],"净水面变化_km2":round(a["gain"]-a["loss"],6)})
    demo = bool(info["demo"] or any("模拟" in x["水文来源"] for x in inputs))
    hydro = "模拟配流，仅供演示" if demo else ("未配流" if any(x["流量(m³/s)"] in ("",None) for x in inputs) else "已按同日流量筛选")
    meta.update(inputs=inputs,series=dict(info,parameters=series["meta"]["parameters"],
                inputs=series["meta"].get("inputs",[])),demo=demo,hydro=hydro)
    notes = [f"{hydro}。水边线受过境水位、浑水和滩地含水量影响。水陆转换仅表示水面范围变化。",
             f"固定测线沿用 {info['base']} 年布设位置。面向下游，向左为正，向右为负。年速率按实际相隔天数和 365.2425 天/年换算。",
             "主统计取两期均完整、单段的固定线。多段水体只量中心所在段并单列待复核。中心线多交点、交角小于 45°、测线缺测或端点触水时留空。",
             "弯曲度取共用首末可测线之间的中心线路径长与弦长之比，端点可含待复核线。各年有效测线和计算区间会变化，弯道处测线可能交叉。"]
    masks = [{k:f[k] for k in ("year","date","crs","sid","tif")} for f in (first,last)]
    samples = water_validation.blind(water_validation.samples(first)+water_validation.samples(last))
    return dict(change,first=_display(first),last=_display(last),rows=pair["rows"],summary=[summary],samples=samples,masks=masks,
                trend=trend,track=track,notes=notes,demo=demo)


def _sample_points(masks):
    if not isinstance(masks,list) or len(masks) not in (1,2):
        raise ValueError("请选择一景或两期水体掩膜。")
    points = []
    for f in masks:
        raw,_ = series_export._mask(f)
        with MemoryFile(raw) as mem,mem.open(driver="GTiff",GEOREF_SOURCES="INTERNAL") as ds:
            points.extend(water_validation.samples(dict(f,mask=ds.read(1),transform=ds.transform)))
    return points


def _with_grid(fn, *args):
    try:
        with geo.rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",GDAL_PAM_ENABLED="NO",PROJ_NETWORK="OFF"):
            if (geo._wheel / "proj_data" / "proj.db").is_file():
                geo.rasterio.env.set_proj_data_search_path(str(geo._wheel / "proj_data"))
            return fn(*args)
    except (KeyError,IndexError,TypeError,geo.rasterio.errors.RasterioError) as exc:
        raise ValueError("多年河宽记录不完整，请重新测宽后再分析。") from exc


def blind_samples(masks):
    return water_validation.blind(_with_grid(_sample_points,masks))


def score(masks, refs):
    return water_validation.score(_with_grid(_sample_points,masks),refs)


def analyze(series, opts, meta):
    return _with_grid(_compute,series,opts,meta)
