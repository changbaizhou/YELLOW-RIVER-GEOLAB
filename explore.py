"""按断面年栏与指定水文站配对，计算含并列秩的 Spearman 相关。"""
from collections import defaultdict
from statistics import correlation

from assemble import _annual
from eds import PARTS
from sections import _number, _text, _year

NET = "净冲淤面积_m2"


def _years(rows, station, label):
    years = defaultdict(list)
    for i, row in enumerate(rows, 2):
        if str(row.get("站名", "")).strip() == station:
            try:
                years[_year(row.get("年份"))].append(row)
            except ValueError as exc:
                raise ValueError(f"{label}第{i}行，{exc}") from None
    if not years:
        raise ValueError(f"{label}找不到站名 {station}，请核对站名映射")
    return years


def _one(index, year, name):
    group = index.get(year)
    if not group:
        raise ValueError(f"{name}缺测")
    if len(group) != 1:
        raise ValueError(f"{name}同站同年重复")
    record = group[0]
    remark = str(record.get("备注") or "").strip()
    if remark:
        raise ValueError(f"{name}备注：{remark}")
    return record


def _ranks(values):
    # 并列值取其所占名次的均值。
    pos = defaultdict(list)
    for i, v in enumerate(sorted(values), 1):
        pos[v].append(i)
    rank = {v: sum(p) / len(p) for v, p in pos.items()}
    return [rank[v] for v in values]


def pair(edsrows, annualrows, opts):
    site = _text(opts.get("site"), "断面站")
    station = _text(opts.get("station"), "水文站")
    part = opts.get("part", NET)
    if part not in (*PARTS, NET):
        raise ValueError("请选择原表地貌单元或净冲淤面积")
    lag = _number(opts.get("lag", 0), "滞后年数")
    if lag not in (0, 1):
        raise ValueError("水沙年份仅支持当年或前一年")
    lag = int(lag)
    sections = _years(edsrows, site, "断面年表")
    annual = _years(annualrows, station, "水沙年表")
    rows, excluded, stats = [], [], []
    for year in range(min(sections), max(sections) + 1):
        hyear = year - lag
        try:
            response = _one(sections, year, "断面年表")
            area = _number(response.get(part), part)
            if part != NET and area == 0:
                raise ValueError("地貌单元原表零值可能表示单元缺失或无变化")
            record = _one(annual, hyear, "水沙年表")
            q, s, _ = _annual(record, hyear)
            note = str(record.get("说明") or "").strip()
            if note and note != "全年日序列齐全":
                raise ValueError(f"水沙表说明：{note}")
            rows.append({"年份": year, "水沙年份": hyear, "断面站": site, "水文站": station,
                         "指标": part, "径流量_亿m3": q, "输沙量_亿t": s, "冲淤面积_m2": area})
        except ValueError as exc:
            excluded.append({"年份": year, "水沙年份": hyear, "原因": str(exc)})
    notes = [
        f"{site}断面年栏与{station}站{'前一' if lag else '同'}年水沙配对。核对测量日期、汛期和自然年统计边界，异站配对需考虑沿程水沙变化。",
        "剔除缺测、重复、带备注及非完整年度，不插补。年输沙量统一为亿t，万t除以10 000。年表无有效天数字段时须另核完整性。",
        "断面面积正值为淤积、负值为冲刷。Spearman 系数描述秩相关，并列值取平均秩。共同趋势、时间自相关和工程调度均可影响结果，因果机制需单独检验。",
    ]
    if part != NET:
        notes.append("单元零值含缺失或无变化两种情形，统一剔除可能造成选择偏差。")
    y = _ranks([r["冲淤面积_m2"] for r in rows])
    for key in ("径流量_亿m3", "输沙量_亿t"):
        x = _ranks([r[key] for r in rows])
        rho = None
        if len(rows) >= 3 and len(set(x)) > 1 and len(set(y)) > 1:
            rho = correlation(x, y)
        else:
            notes.append(f"{key}有效配对少于3条或存在常数列，相关系数留空。")
        stats.append({"因子": key, "n": len(rows), "rho": rho})
    return {"rows": rows, "excluded": excluded, "notes": notes, "stats": stats}
