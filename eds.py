"""Eds_YellowRiver_1966-2014 原始工作簿四站地貌单元年冲淤面积。"""

from io import BytesIO
from math import isfinite
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook


PARTS = (
    "左生产堤内高滩", "生产堤外左高滩", "左高滩岸", "左低滩", "左低滩岸", "河底",
    "右低滩岸", "右低滩", "右高滩岸", "生产堤外右高滩", "右生产堤内高滩",
)
_STATIONS = ("夹河滩", "高村", "泺口", "利津")
# 原表个别折算值只保留 5 位小数。
_TOL = 0.00001


def _check_year(r, previous):
    """核对原表年栏与季节栏的对应关系，保留原表值。"""
    notes = []
    annual = r[23:34]
    seasonal = [a + b for a, b in zip(r[1:12], r[12:23])]
    if abs(sum(annual) - r[34]) > _TOL:
        raise ValueError("年冲淤面积与 11 个地貌单元之和不符，请核对 X 至 AI 列。")
    gap = r[0] - previous[0] if previous else 1
    divided = []
    for name, value, total in zip(PARTS, annual, seasonal):
        if abs(value - total) <= _TOL:
            continue
        if gap > 1 and abs(value - total / gap) <= _TOL:
            divided.append(name)
        else:
            notes.append(f"{name}年值 {value:.6g} 与汛期、非汛期合计 {total:.8g} m² 不符，保留年栏值")
    if gap > 1:
        if all(abs(v - s / gap) <= _TOL for v, s in zip(annual, seasonal)):
            notes.append(f"跨 {gap} 年，年栏按两季合计除以 {gap} 折算")
        elif divided:
            notes.append(f"跨 {gap} 年，仅{'、'.join(divided)}按两季合计除以 {gap} 折算，年栏口径混合")
        else:
            notes.append(f"距上一条记录 {gap} 年，请核对年栏折算口径")
    if previous and abs(r[35] - previous[35] - r[34]) > _TOL:
        notes.append("原表累积值增量与年值不符，取年栏值")
    return "；".join(notes)


def _parse(book):
    rows = []
    notes = [
        "取 Tab.2–5 年栏 X–AI，单位 m²，正值为淤积，负值为冲刷。断面面积变化与河段冲淤体积、泥沙质量须区分。",
        "原表 0 表示该单元缺失或两次测量无变化。夹河滩缺 1990–2007 年，其余三站缺 1990–2005 年和 2007 年，未插补。",
        "跨年折算值与单年记录分开使用。折算和异常已逐行标注，保留年栏原值。",
    ]
    for i, station in enumerate(_STATIONS, 2):
        name = f"Tab.{i}"
        if name not in book.sheetnames:
            raise ValueError(f"缺少 {name}，请导入 Eds_YellowRiver_1966-2014 原始 XLSX。")
        sheet = book[name]
        table = list(sheet.iter_rows(max_col=36, max_row=41, values_only=True))
        if (len(table) < 7 or station not in str(table[0][0])
                or table[2][0] != "Unit：m2" or table[4][23] != "年冲淤面积"
                or table[6][:36] != ("年份",) + PARTS * 3 + ("冲淤面积", "累积冲淤面积")):
            raise ValueError(f"{name} 的站名、单位或表头不符，请导入原始工作簿。")
        years = [*range(1966, 1990), *([] if i == 2 else [2006]), *range(2008, 2015)]
        previous = None
        for n, year in enumerate(years, 8):
            if n > len(table) or table[n - 1][0] != year:
                raise ValueError(f"{name} 第 {n} 行应为 {year} 年，请核对年份、顺序与缺测时段。")
            r = table[n - 1]
            if not all(type(v) in (int, float) and isfinite(v) for v in r[1:36]):
                raise ValueError(f"{station} {year} 年数据不全，请使用原表或在 Excel 中重算公式后保存。")
            try:
                remark = _check_year(r, previous)
            except ValueError as exc:
                raise ValueError(f"{station} {year} 年{exc}") from exc
            rows.append({"站名": station, "年份": year, **dict(zip(PARTS, r[23:34])),
                         "净冲淤面积_m2": r[34], "备注": remark})
            previous = r
    return {"rows": rows, "notes": notes}


def read(data: bytes):
    """读取数据集发布版的年度值和公式缓存，不执行工作簿中的公式。"""
    if not data or len(data) > 10 * 1024 * 1024:
        raise ValueError("请导入 10 MB 以内的 Eds_YellowRiver_1966-2014 原始 XLSX。")
    try:
        with ZipFile(BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 32 * 1024 * 1024:
                raise ValueError("工作簿解压后超过 32 MB。")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            return _parse(book)
        finally:
            book.close()
    except ValueError:
        raise
    except (BadZipFile, KeyError, OSError, RuntimeError, TypeError, IndexError) as exc:
        raise ValueError("无法读取工作簿，请导入完整的 Eds_YellowRiver_1966-2014 原始 XLSX。") from exc
