"""逐景读取年度二值 GeoTIFF。在每年与基年的共同有效范围内比较。"""
import hashlib
import io
import re
import zipfile
import zlib

if __package__:
    from . import geo, transects
else:
    import geo, transects


_LIMIT = 256 * 1024**2
_TOTAL = 4 * 1024**3
_YEAR = re.compile(r"(?<!\d)([0-9]{4})(?!\d)")


def _index(archive, excluded):
    annual = {}
    total = 0
    for item in archive.infolist():
        total += item.file_size
        if total > _TOTAL:
            raise ValueError("ZIP 总展开量超过 4 GiB，请先分批。")
        if item.is_dir() or not item.filename.lower().endswith((".tif", ".tiff")):
            continue
        if item.file_size > _LIMIT:
            raise ValueError("单景 GeoTIFF 超过 256 MiB，请裁剪后再导入。")
        name = item.filename.replace("\\", "/").split("/")[-1]
        match = _YEAR.search(name)
        if not match:
            excluded.append({"年份":None,"来源":item.filename,"原因":"文件名缺独立四位年份，未读取","SHA256":""})
            continue
        year = int(match.group())
        if year in annual:
            raise ValueError(f"{year} 年存在多景影像，每年只保留一份二值 GeoTIFF。")
        annual[year] = item
        if len(annual) > 100:
            raise ValueError("每批最多 100 期，请保留同一基年分批。")
    if len(annual) < 2:
        raise ValueError("至少需要两个年份的 .tif 或 .tiff，文件名请包含独立四位年份。")
    return sorted(annual.items())


def _read(archive, item):
    if item.flag_bits & 1 or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError("请使用无密码的普通 ZIP，采用存储或 Deflate 压缩。")
    try:
        with archive.open(item) as source:
            data = source.read(item.file_size + 1)
        if len(data) != item.file_size:
            raise ValueError("影像解压长度与目录不符。")
        return data
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError("ZIP 内的影像读取失败，请检查文件完整性。") from exc


def analyze(buf: bytes, lines: list[dict], opts: dict):
    """按文件名首个独立四位年份排序。lines 为空时只统计面积。"""
    if not isinstance(buf, bytes) or len(buf) > _LIMIT:
        raise ValueError("请提供不超过 256 MiB 的 ZIP 文件。")
    if not isinstance(lines, list) or not isinstance(opts, dict) or opts.get("mode","mask") != "mask":
        raise ValueError("批处理需要年度二值掩膜、测线列表（可为空）和参数字典。")
    try:
        archive = zipfile.ZipFile(io.BytesIO(buf))
    except (zipfile.BadZipFile, UnicodeError, NotImplementedError) as exc:
        raise ValueError("请检查 ZIP 文件是否完整、文件名编码是否正确。") from exc
    rows, line_rows, excluded = [], [], []
    notes = [
        "按文件名中首个独立四位年份排序，以最早年份为固定基年。净变化为当年减基年。背景取 0，目标取 1。",
        "每行只统计当年和基年共同有效的像元，覆盖率分母为窗口全部像元。不同年份有效范围可能不同，即使覆盖率相同也应检查缺测位置。跨年拟合前宜统一有效区。",
        "面积、交长的含义由输入掩膜定义。请核对各年时相、水位、影像分辨率和分类方法。SHA256 对应解压后的源影像。",
    ]
    with archive:
        records = _index(archive, excluded)
        base_year = records[0][0]
        for year, item in records:
            image = None
            try:
                image = _read(archive, item)
                if year == base_year:
                    base = image
                meta, _, diff = geo.analyze(base, image, {"mode":"mask","window":opts.get("window")})
            except ValueError as exc:
                if year == base_year:
                    raise ValueError(f"基年 {year} 无法分析，请检查最早年份的影像及窗口。{exc}") from exc
                excluded.append({"年份":year,"来源":item.filename,"原因":str(exc),
                                 "SHA256":hashlib.sha256(image).hexdigest() if image is not None else ""})
                continue
            image = None
            source = {"来源":item.filename,"SHA256":meta["sha256"][1]}
            n = meta["width"] * meta["height"]
            valid = meta["valid"]
            flags = []
            if year == base_year:
                base_valid = valid
                notes.append(f"坐标系 {meta['crs']}，窗口按起始列、起始行、宽、高记录为 {meta['window']}。")
                notes.extend(msg for msg in meta["notes"] if "投影" in msg or "椭球" in msg)
            if valid != n:
                flags.append("共同有效区小于基年有效区" if valid < base_valid else "基年有缺测")
            if not meta["after"] or not meta["before"]:
                flags.append("有一期未检出目标")
            if lines:
                measured = transects.measure(diff, lines, {"crs":opts.get("crs")})
                if year == base_year:
                    notes.extend(measured["notes"])
                    notes.append("逐线表中，前期为基年，后期为当年。交长只累加共同有效线段，需结合各线质量标记与有效长度复核。")
                concerns = 0
                for line in measured["rows"]:
                    concerns += line["质量标记"] != "完整覆盖"
                    line_rows.append({"年份":year,"基年":base_year,"交长_m":line["后期交长_m"],
                                      "基年交长_m":line["前期交长_m"],**line,**source})
                if concerns:
                    flags.append(f"{concerns} 条测线需复核")
            rows.append({"年份":year,"面积_km2":meta["after"],"基年面积_km2":meta["before"],
                         "共同有效率_pct":100*valid/n,"净变化_km2":meta["delta"],
                         "复核":"、".join(flags) or "完整覆盖","基年":base_year,
                         "共同有效像元":valid,"共同有效面积_km2":meta["valid_area"],
                         "新增_km2":meta["gain"],"消失_km2":meta["lost"],"重叠_km2":meta["common"],**source})
            del diff
    if len(rows) == 1:
        notes.append("仅基年通过检查，请查看跳过原因并补充可比年份。")
    return {"rows":rows,"lines":line_rows,"excluded":excluded,"notes":notes}
