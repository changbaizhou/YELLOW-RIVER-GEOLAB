"""同月逐年选景。只使用影像目录和可选的逐日实测表，不在此处读取影像波段。"""
import calendar
from collections import Counter, defaultdict
import datetime as dt

import hub


_STATUS = {"live":"联网检索", "retry":"重试成功", "backup":"备用目录", "cache":"本机缓存"}


def _integer(value, name):
    number = hub._number(value, name)
    if not number.is_integer():
        raise ValueError(f"{name}须为整数。")
    return int(number)


def _filter(scenes, pattern, start, end, maximum, rejected):
    seen = set()
    for scene in scenes:
        sid = scene.get("影像ID")
        if not isinstance(sid, str) or not pattern.fullmatch(sid):
            rejected["产品编号或传感器不匹配"] += 1
            continue
        if sid in seen:
            rejected["重复编号"] += 1
            continue
        try:
            date = hub._day(scene.get("日期"), "过境日期").isoformat()
            cloud = hub._cloud(scene.get("云量(%)"), "整景云量", offline=False)
        except ValueError:
            rejected["日期或云量异常"] += 1
            continue
        if not start <= date <= end:
            rejected["超出查询月份"] += 1
        elif cloud is None:
            rejected["云量缺失"] += 1
        elif cloud > maximum:
            rejected["整景云量超限"] += 1
        else:
            seen.add(sid)
            yield {**scene, "日期":date, "云量(%)":cloud}


def select(opts, search, daily=None, stopped=None):
    """search 接收单月目录参数，返回 (rows, info)。年内排序为 1 的记录是当年首选。"""
    sensor = str(opts.get("sensor", "")).strip().lower()
    if sensor not in ("landsat", "sentinel"):
        raise ValueError("传感器仅支持 landsat 或 sentinel。")
    first, pattern = (1982, hub.LANDSAT) if sensor == "landsat" else (2015, hub.SENTINEL)
    last = dt.datetime.now(hub.CN).year
    start = _integer(opts.get("start"), "起始年")
    end = _integer(opts.get("end"), "终止年")
    month = _integer(opts.get("month"), "月份")
    if not first <= start <= end <= last or end-start >= 60:
        raise ValueError(f"年份须在 {first}～{last} 年内，起始年不晚于终止年，每批最多 60 年。")
    if not 1 <= month <= 12:
        raise ValueError("月份应为 1～12。")
    if not opts.get("bbox") or not str(opts["bbox"]).strip():
        raise ValueError("请填写研究范围。")
    bbox = hub._extent(opts["bbox"])
    maximum = hub._cloud(opts.get("cloud"), "最大云量")
    if maximum is None:
        raise ValueError("请填写最大云量。")
    demo = False
    source = "未配流"
    notes = ["按北京时间逐年检索同一月份。各年候选依次按整景云量、距月中天数、日期和产品编号升序排列，年内排序 1 为首选。",
             "整景云量用于初筛，提取后需检查研究范围内的有效覆盖和河道云影。"]
    if daily is not None:
        flow = dict(qmin=opts.get("qmin"), qmax=opts.get("qmax"), cloud=maximum, station=opts.get("station"))
        # 联网前检查站名、重复日期、表头及流量条件。
        hub.match_scenes([], daily, period=(start,end,month), **flow)
        demo = any("模拟" in str(r.get("来源","")) for r in daily)
        source = "含模拟数据" if demo else "上传逐日水文表"
        notes.append("按指定站北京时间同日日均流量筛选，沿程传播时间与洪水涨落需另行核对。")
        if demo:
            notes.append("水文表含模拟数据，配流结果仅供演示。")
    else:
        notes.append("未配流。跨年比较前需核对同期水位与流量。")

    stats, candidates, rows = [], [], []
    rejected = defaultdict(Counter)
    for year in range(start, end+1):
        if stopped and stopped():
            break
        first_day = dt.date(year, month, 1).isoformat()
        last_day = dt.date(year, month, calendar.monthrange(year, month)[1]).isoformat()
        query = dict(sensor=sensor, start=first_day, end=last_day, bbox=bbox, limit=100)
        stat = {"年份":year, "目录景数":"", "合格景数":"", "状态":"检索失败", "说明":"",
                "目录":"", "获取时间":"", "清单状态":"", "水文来源":source}
        stats.append(stat)
        try:
            scenes, info = search(query)
        except (ValueError, OSError) as exc:
            stat["说明"] = str(exc) or "影像目录连接失败。"
            continue
        stat["目录景数"] = len(scenes)
        stat["目录"] = info.get("provider", "")
        stat["获取时间"] = info.get("fetched", "")
        stat["清单状态"] = _STATUS.get(info.get("mode"), "未知")
        stat["说明"] = info.get("reason", "")
        if len(scenes) >= query["limit"]:
            stat["说明"] += "已达 100 景上限，仅在返回的清单中排序。"
        candidates.extend(_filter(scenes, pattern, first_day, last_day, maximum, rejected[year]))

    # 合并各年的合格影像后一次配流，避免对每年重复解析整张水文表。
    if daily is not None and candidates:
        candidates = hub.match_scenes(candidates, daily, **flow)
    groups = defaultdict(list)
    for row in candidates:
        year = int(row["日期"][:4])
        if daily is not None and row["筛选"] != "入选":
            rejected[year][row["理由"]] += 1
        else:
            groups[year].append(row)
    for stat in stats:
        if stat["目录景数"] == "":
            continue
        year = stat["年份"]
        group = groups[year]
        middle = (calendar.monthrange(year, month)[1]+1)/2
        group.sort(key=lambda r:(r["云量(%)"], abs(int(r["日期"][-2:])-middle), r["日期"], r["影像ID"]))
        stat["合格景数"] = len(group)
        stat["状态"] = "已选景" if group else ("无合格景" if stat["目录景数"] else "无影像")
        if rejected[year]:
            stat["说明"] += "、".join(f"{k} {v} 景" for k,v in rejected[year].items()) + "。"
        for rank, row in enumerate(group, 1):
            rows.append({"年份":year, "年内排序":rank, **row, "目录":stat["目录"],
                         "获取时间":stat["获取时间"], "清单状态":stat["清单状态"], "水文来源":source})
    return dict(rows=rows, stats=stats, notes=notes, demo=demo)
