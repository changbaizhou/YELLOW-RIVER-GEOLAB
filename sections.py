"""固定横断面差分与逐年河床高程变化的历史回估。输入为已解析的表格行。"""
from collections import defaultdict
from datetime import date, datetime
from math import fsum, isfinite
import re

import numpy as np


SECTION_COLUMNS = ["断面编号", "测次日期", "起点距_m", "高程_m", "高程基准", "来源", "里程_km"]
MODEL_COLUMNS = ["断面编号", "年份", "径流量_亿m3", "输沙量_亿t", "前期河宽_m",
                 "遥感水面宽变化_m", "平均床面高程变化_m", "来源"]


def _text(value, key):
    s = "" if value is None else str(value).strip()
    if s.lower() in {"", "-", "—", "null", "nan", "none", "未知", "缺测"}:
        raise ValueError(f"{key}缺失")
    if len(s) > 512:
        raise ValueError(f"{key}过长，请精简名称或来源")
    return s


def _number(value, key):
    try:
        v = float(_text(value, key))
    except ValueError:
        raise ValueError(f"{key}须为有效数字") from None
    if not isfinite(v) or v == -9999 or abs(v) >= 1e10:
        raise ValueError(f"{key}出现缺测码或超范围数值，请核对单位")
    return v


def _date(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    value = str(value).strip().replace("/", "-")
    value = re.sub(r"[ T]00:00(?::00(?:\.0+)?)?$", "", value)
    try:
        return datetime.strptime(value, "%Y%m%d" if re.fullmatch(r"\d{8}", value) else "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise ValueError("测次日期请填写为 YYYY-MM-DD") from None


def _year(value):
    y = _number(value, "年份")
    if not y.is_integer() or not 1000 <= y <= 9999:
        raise ValueError("年份请填写四位整数")
    return int(y)


def _flag(opts, key):
    raw = opts.get(key, False)
    if isinstance(raw, bool):
        return raw
    if str(raw).lower() in ("1", "true", "on"):
        return True
    if str(raw).lower() in ("0", "false", "off", ""):
        return False
    raise ValueError(f"{key}应为开关值")


def _check_rows(rows, columns):
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise ValueError("请导入带表头的数据行")
    missing = [c for c in columns if c not in rows[0]]
    if missing:
        raise ValueError("缺少列：" + "、".join(missing))
    for i, row in enumerate(rows, 2):
        if not isinstance(row, dict):
            raise ValueError(f"第{i}行格式无效")


def _is_demo(sources, opts):
    marks = {bool(re.search(r"模拟|虚构|合成样本|\bdemo\b|synthetic", s, re.I)) for s in sources}
    if len(marks) > 1:
        raise ValueError("来源含模拟与未标记数据，请拆开计算")
    return True in marks or _flag(opts, "demo")


def _profile(name, a, b, volume):
    # 两期分别保留原始折点，按共同覆盖区间内的并集插值，不外推。
    curves = []
    for points in (a, b):
        if len(points) < 2:
            raise ValueError(f"断面 {name} 每期至少需要2个点")
        arr = np.array(sorted(points))
        if np.any(np.diff(arr[:, 0]) <= 0):
            raise ValueError(f"断面 {name} 同一测次起点距重复，请先核对")
        curves.append(arr)
    x1, x2 = (c[:, 0] for c in curves)
    left, right = max(x1[0], x2[0]), min(x1[-1], x2[-1])
    if left >= right:
        raise ValueError(f"断面 {name} 两期没有可比较的重叠区间")
    clipped = x1[0] != x2[0] or x1[-1] != x2[-1]
    if volume and clipped:
        raise ValueError(f"断面 {name} 两期左右端点不同，请先统一控制范围再计算体积")
    x = np.union1d(x1, x2)
    x = x[(x >= left) & (x <= right)]
    u = np.interp(x, x1, curves[0][:, 1])
    v = np.interp(x, x2, curves[1][:, 1])
    # 若高差变号，交点两侧分别是冲刷和淤积，须拆开后统计。
    d = v - u
    idx = np.flatnonzero(d[:-1] * d[1:] < 0)
    if len(idx):
        f = d[idx] / (d[idx] - d[idx + 1])
        cross_x = x[idx] + f * (x[idx + 1] - x[idx])
        cross_z = u[idx] + f * (u[idx + 1] - u[idx])
        x = np.insert(x, idx + 1, cross_x)
        u = np.insert(u, idx + 1, cross_z)
        v = np.insert(v, idx + 1, cross_z)
    d = v - u
    areas = np.diff(x) * (d[1:] + d[:-1]) / 2
    pos, neg = fsum(areas[areas > 0]), fsum(areas[areas < 0])
    length = float(right - left)
    return {
        "id": name, "left": float(left), "right": float(right), "length": length,
        "plus": pos, "minus": neg, "net": pos + neg, "mean": (pos + neg) / length,
        "points": np.column_stack((x, u, v)).tolist(), "clipped": bool(clipped),
        "n_before": len(a), "n_after": len(b),
    }


def analyze(rows, opts):
    """计算各固定横断面的面积变化。显式确认后，对相邻测线按平均断面积法积分。"""
    _check_rows(rows, SECTION_COLUMNS[:-1])
    before, after = _date(opts.get("before")), _date(opts.get("after"))
    if before >= after:
        raise ValueError("前期日期须早于后期日期")
    if not _flag(opts, "confirmed"):
        raise ValueError("请先确认两期测线、起点、方向和高程基准一致，计算区间无缺测")
    volume = _flag(opts, "volume")
    groups = defaultdict(lambda: defaultdict(list))
    chainage, sources, datums = {}, defaultdict(set), set()
    for i, row in enumerate(rows, 2):
        try:
            t = _date(row.get("测次日期"))
            if t not in (before, after):
                continue
            sid = _text(row.get("断面编号"), "断面编号")
            x = _number(row.get("起点距_m"), "起点距_m")
            z = _number(row.get("高程_m"), "高程_m")
            datums.add(_text(row.get("高程基准"), "高程基准"))
            sources[sid].add(_text(row.get("来源"), "来源"))
            km = row.get("里程_km")
            if km is not None and str(km).strip():
                km = _number(km, "里程_km")
                if km != chainage.setdefault(sid, km):
                    raise ValueError(f"断面 {sid} 里程不一致")
            groups[sid][t].append((x, z))
        except ValueError as exc:
            raise ValueError(f"第{i}行，{exc}") from None
    if not groups:
        raise ValueError("未找到指定两次测量的断面")
    if len(datums) != 1:
        raise ValueError("存在不同高程基准，请统一后再计算")
    datum = datums.pop()
    demo = _is_demo((s for values in sources.values() for s in values), opts)
    notes = ["模拟数据仅供演示。" if demo else "数据来源由导入表提供，测线及测次可比性需独立核实。",
             "共同范围内分段线性插值，在两期曲线交点分开积分。正为淤积，负为冲刷。"]
    if volume:
        if len(groups) < 2 or len(chainage) != len(groups):
            raise ValueError("计算体积至少需要两个断面，每个断面均须提供沿河里程_km")
        if len(set(chainage.values())) != len(groups):
            raise ValueError("断面里程重复，请核实沿河顺序")
    sections, summary = [], []
    for sid in sorted(groups, key=lambda k: (chainage.get(k, float("inf")), k)):
        record = groups[sid]
        if len(record) != 2:
            raise ValueError(f"断面 {sid} 缺少一个指定测次，无法成对比较")
        sec = _profile(sid, record[before], record[after], volume)
        sec.update(km=chainage.get(sid), source="、".join(sorted(sources[sid])))
        sections.append(sec)
        summary.append({
            "断面编号": sid, "里程_km": sec["km"], "前期": before, "后期": after,
            "计算起点_m": sec["left"], "计算终点_m": sec["right"],
            "淤积面积_m2": sec["plus"], "冲刷面积_m2": sec["minus"],
            "净冲淤面积_m2": sec["net"], "平均床面高程变化_m": sec["mean"],
            "高程基准": datum, "来源": sec["source"], "模拟数据": "是" if demo else "否",
        })
    if any(s["clipped"] for s in sections):
        notes.append("部分测线端点不同，仅积分两期重叠部分。请查看各断面计算起止位置。")
    intervals = []
    if volume:
        for a, b in zip(sections, sections[1:]):
            dist = (b["km"] - a["km"]) * 1000
            intervals.append({
                "起断面": a["id"], "止断面": b["id"], "间距_m": dist,
                "净冲淤体积_m3": (a["net"] + b["net"]) * dist / 2,
                "前期": before, "后期": after, "模拟数据": "是" if demo else "否",
            })
        notes.append("净体积按相邻断面净面积的均值乘沿河间距累加，只覆盖首末测线之间的河段。")
    return {
        "before": before, "after": after, "demo": demo, "datum": datum,
        "sections": sections, "summary": summary, "intervals": intervals, "notes": notes,
        "volume": fsum(d["净冲淤体积_m3"] for d in intervals) if intervals else None,
    }


def _model_inputs(rows):
    """接受水沙模块完整年度两列原名，拒绝累积天数不足的记录。"""
    _check_rows(rows, ["断面编号", "年份", *MODEL_COLUMNS[4:]])
    converted = False
    result = []
    for i, row in enumerate(rows, 2):
        item = row.copy()
        for key, alt, factor in [("径流量_亿m3", "年径流量(亿m³)", 1),
                                 ("输沙量_亿t", "年输沙量(万t)", 10000)]:
            if alt not in row:
                if key not in row:
                    raise ValueError(f"第{i}行缺少列 {key} 或 {alt}")
                continue
            if key in row:
                raise ValueError(f"第{i}行的 {key} 与 {alt} 请仅保留一列")
            try:
                item[key] = _number(row[alt], alt) / factor
            except ValueError as exc:
                raise ValueError(f"第{i}行，{exc}，请检查年序列完整性") from None
            converted |= factor != 1
        result.append(item)
    return result, converted


def model(rows, opts):
    """按完整年份划分训练与留出期。固定岭惩罚，不用留出期信息拟合任何参数。"""
    rows, converted = _model_inputs(rows)
    split = _year(opts.get("split"))
    samples, seen = [], set()
    for i, row in enumerate(rows, 2):
        try:
            sid, y = _text(row.get("断面编号"), "断面编号"), _year(row.get("年份"))
            src = _text(row.get("来源"), "来源")
            values = [_number(row.get(k), k) for k in MODEL_COLUMNS[2:7]]
            q, s, width = values[:3]
            if q < 0 or s < 0 or width <= 0:
                raise ValueError("径流量和输沙量须非负，前期河宽须大于零")
            if (sid, y) in seen:
                raise ValueError(f"断面 {sid} 在{y}年重复")
            seen.add((sid, y))
            samples.append((y, sid, values, src))
        except ValueError as exc:
            raise ValueError(f"第{i}行，{exc}") from None
    samples.sort()
    demo = _is_demo((r[3] for r in samples), opts)
    train = [r for r in samples if r[0] < split]
    test = [r for r in samples if r[0] >= split]
    if len(train) < 8 or len({r[0] for r in train}) < 4:
        raise ValueError("训练期至少需要4个年份、8条有效记录")
    if len({r[0] for r in test}) < 2:
        raise ValueError("留出期至少需要2个年份")
    if {r[1] for r in test} - {r[1] for r in train}:
        raise ValueError("留出期包含没有训练历史的断面，请单独开展跨断面验证")
    x, hold = (np.array([r[2] for r in part]) for part in (train, test))
    x, y = x[:, :-1], x[:, -1]
    h, actual = hold[:, :-1], hold[:, -1]
    mu, sd = x.mean(axis=0), x.std(axis=0)
    for name, scale in zip(MODEL_COLUMNS[2:6], sd):
        if scale <= 1e-12:
            raise ValueError(f"训练期 {name} 缺少变化，无法比较该特征")
    if y.std() <= 1e-12:
        raise ValueError("训练期平均床面高程变化为常数")
    z = (x - mu) / sd
    test_z = (h - mu) / sd
    notes = ["模拟数据仅用于演示，误差不代表实测精度。" if demo else "输入数据及两期影像的流量可比性需独立核实。",
             "固定岭惩罚系数1，训练期按列标准化，截距不惩罚。按整年留出，同一断面可跨时间出现。",
             "模型使用当年水沙量与同期遥感指标，评估历史回估误差。结果只适用于本次留出期，系数仅反映条件关联。"]
    if converted:
        notes.append("年输沙量按原列单位万t除以10 000，转换为亿t。")
    if np.linalg.matrix_rank(z) < z.shape[1]:
        notes.append("训练特征存在线性依赖，单个系数的解释受限。")
    outside = int(np.any((h < x.min(axis=0)) | (h > x.max(axis=0)), axis=1).sum())
    if outside:
        notes.append(f"留出期有{outside}条记录至少一项特征超出训练范围，涉及外推。")
    coefs = []
    def fit(n, name):
        design = z[:, :n]
        beta = np.linalg.solve(design.T @ design + np.eye(n), design.T @ (y - y.mean()))
        for j in range(n):
            coefs.append({
                "模型": name, "变量": MODEL_COLUMNS[2+j], "训练均值": float(mu[j]),
                "训练标准差": float(sd[j]), "增加一标准差的系数_m": float(beta[j]),
                "标准化后截距_m": float(y.mean()),
            })
        return y.mean() + test_z[:, :n] @ beta
    base, remote = fit(3, "水沙与前期河宽"), fit(4, "加入遥感")
    zero_mae, base_mae, rs_mae = (float(np.abs(actual - pred).mean()) for pred in (0, base, remote))
    gain = base_mae - rs_mae
    predictions = [{
        "断面编号": row[1], "年份": row[0], "参考变化_m": float(actual[i]),
        "水沙与前期河宽_m": float(base[i]), "加入遥感_m": float(remote[i]),
        "基线绝对误差_m": float(abs(base[i] - actual[i])),
        "加入遥感绝对误差_m": float(abs(remote[i] - actual[i])),
        "来源": row[3], "模拟数据": "是" if demo else "否",
    } for i, row in enumerate(test)]
    return {
        "demo": demo, "split": split, "train_n": len(train), "test_n": len(test),
        "train_years": [train[0][0], train[-1][0]], "test_years": [test[0][0], test[-1][0]],
        "mae_zero": zero_mae, "mae_base": base_mae, "mae_rs": rs_mae, "improvement": gain,
        "improvement_pct": 100 * gain / base_mae if base_mae > 1e-12 else None,
        "predictions": predictions, "coefficients": coefs, "notes": notes,
    }
