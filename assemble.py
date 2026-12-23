"""将同断面相邻年界的实测地形、同期遥感水面宽与完整年水沙配对。"""
from calendar import isleap
from collections import defaultdict

import sections


WIDTH_COLUMNS = ["断面编号", "测次日期", "水面宽_m", "站名", "来源"]
HYDRO_COLUMNS = ["站名", "年份", "年径流量(亿m³)", "年输沙量(亿t)"]


def _annual(row, year):
    days = 366 if isleap(year) else 365
    for col in ("全年天数", "流量有效天数", "输沙有效天数"):
        if col in row and sections._number(row[col], col) != days:
            raise ValueError(f"{year}年{col}不足或有误，应为{days}天")
    q = sections._number(row.get("年径流量(亿m³)"), "年径流量(亿m³)")
    units = [k for k in ("年输沙量(亿t)", "年输沙量(万t)") if k in row]
    if len(units) != 1:
        raise ValueError("须提供唯一的年输沙量(亿t)或年输沙量(万t)列")
    key = units[0]
    s = sections._number(row[key], key)
    if q < 0 or s < 0:
        raise ValueError("年径流量和年输沙量须非负")
    return q, s / 10000 if key == "年输沙量(万t)" else s, key


def _width(items):
    if not items:
        raise ValueError("缺少该日遥感水面宽")
    if len(items) > 1:
        raise ValueError("同一断面同一测次有重复遥感水面宽")
    row = items[0]
    w = sections._number(row.get("水面宽_m"), "水面宽_m")
    if w <= 0:
        raise ValueError("水面宽_m须大于零")
    return w, sections._text(row.get("站名"), "站名"), sections._text(row.get("来源"), "遥感来源")


def build(profiles, hydro, widths, opts):
    """confirmed 确认固定测线和影像可比性。boundary 选 01-01（默认）或 12-31。"""
    if not sections._flag(opts, "confirmed"):
        raise ValueError("请确认固定测线同向同基准、控制范围内无缺测，配流站和遥感时相可比")
    boundary = opts.get("boundary", "01-01")
    if boundary not in ("01-01", "12-31"):
        raise ValueError("年界请选择 01-01 或 12-31")
    for data, label in [(profiles, "断面"), (hydro, "水沙"), (widths, "遥感")]:
        if not isinstance(data, list) or any(not isinstance(r, dict) for r in data):
            raise ValueError(f"{label}数据须为带表头的表格")
    excluded = []
    rows = []

    def reject(reason, sid="", start="", end="", station="", year=""):
        excluded.append({"断面编号": sid, "前期": start, "后期": end, "站名": station,
                         "年份": year, "原因": reason})

    annual = defaultdict(list)
    for i, row in enumerate(hydro, 2):
        try:
            station = sections._text(row.get("站名"), "站名")
            year = sections._year(row.get("年份"))
            annual[station, year].append(row)
        except ValueError as exc:
            reject(f"水沙表第{i}行，{exc}")

    by_profile, by_width = defaultdict(list), defaultdict(list)
    for table, label, index in ((profiles, "断面", by_profile), (widths, "遥感", by_width)):
        for i, row in enumerate(table, 2):
            try:
                sid = sections._text(row.get("断面编号"), "断面编号")
                day = sections._date(row.get("测次日期"))
                index[sid, day].append(row)
            except ValueError as exc:
                reject(f"{label}表第{i}行，{exc}", str(row.get("断面编号", "")))
    series = defaultdict(list)
    for sid, day in sorted(set(by_profile) | set(by_width)):
        if day[5:] != boundary:
            reject(f"测次日期不在所选年界 {boundary}，不可直接匹配自然年水沙量", sid, day)
        elif (sid, day) not in by_profile:
            reject("遥感宽度无同日断面记录", sid, day)
        else:
            series[sid].append(day)

    for sid, dates in series.items():
        reference = None
        if len(dates) == 1:
            reject("此断面仅一个合格测次，缺少相邻年界", sid, dates[0])
        for start, end in zip(dates, dates[1:]):
            earlier, later = int(start[:4]), int(end[:4])
            if later != earlier + 1:
                reject("断面测次跨越缺测年，禁止拼接", sid, start, end)
                continue
            year = earlier if boundary == "01-01" else later
            station = ""
            try:
                width0, station, src0 = _width(by_width.get((sid, start)))
                width1, station1, src1 = _width(by_width.get((sid, end)))
                if station != station1:
                    raise ValueError(f"前后期配流站不一致，后期为{station1}")
                matches = annual.get((station, year))
                if not matches:
                    raise ValueError("缺少同站对应年份的完整水沙记录")
                if len(matches) != 1:
                    raise ValueError("同站同年水沙记录重复")
                record = matches[0]
                q, s, unit = _annual(record, year)
                pair = by_profile[sid, start] + by_profile[sid, end]
                result = sections.analyze(pair, {"before": start, "after": end, "confirmed": True})
                section = result["sections"][0]
                if section["clipped"]:
                    raise ValueError("两期断面控制范围不一致")
                control = (result["datum"], section["left"], section["right"], section["km"], station)
                if reference and control != reference:
                    raise ValueError("与该断面首个有效年度的基准、控制范围、里程或配流站不一致")
                labels = [str(p["来源"]) for p in pair] + [src0, src1]
                annual_source = str(record.get("来源") or "").strip()
                if annual_source:
                    labels.append(annual_source)
                demo = sections._is_demo(labels, opts)
                line = (f"{'模拟｜' if demo else ''}{start}至{end}｜{result['datum']}｜"
                        f"起点距{section['left']:g}～{section['right']:g} m｜"
                        f"断面 {section['source']}｜遥感 {src0}、{src1}｜"
                        f"水沙 {station} {year}年 {unit} {annual_source}").strip()
                source = sections._text(line, "合并后的来源")
                reference = control
                rows.append(dict(zip(sections.MODEL_COLUMNS, (
                    sid, year, q, s, width0, width1 - width0, section["mean"], source))))
            except ValueError as exc:
                reject(str(exc), sid, start, end, station, year)

    rows.sort(key=lambda row: (row["年份"], row["断面编号"]))
    sections._is_demo((row["来源"] for row in rows), opts)
    notes = [
        ("相邻两年1月1日测次匹配起始年份完整水沙量。" if boundary == "01-01" else
         "相邻两年12月31日测次按年末观测处理，匹配终止年份完整水沙量。"),
        "前期河宽取前期遥感水面宽，宽度变化与断面高程变化均为后期减前期。年输沙量统一为亿t，万t除以10 000。",
        "逐年配对仅校核输入日期、站名、数值与断面控制范围。实际测量时刻、固定测线、可比流量及年度资料完整性需另行核实。",
    ]
    if not rows:
        notes.append("没有可供模型使用的完整配对，请核对年界与剔除原因。")
    if not profiles:
        notes.append("断面表为空。")
    return {"rows": rows, "excluded": excluded, "notes": notes}
