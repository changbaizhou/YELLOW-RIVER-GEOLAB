"""逐年检索同月影像，按局部覆盖和同网格要求选取每年一景。"""
import base64
import hashlib
import json
from statistics import median

import numpy as np
import geo
import hub
import scene_picker
import water
import river_axis
import fixed_width
from rasterio.io import MemoryFile


def _median(values):
    return round(float(median(values)), 3) if values else None


def _options(opts):
    spacing = geo._number(opts.get("spacing"), "测线间距")
    coverage = geo._number(opts.get("coverage"), "范围内最低有效率")
    tries = geo._integer(opts.get("tries"), "每年尝试景数")
    threshold = geo._number(opts.get("threshold"), "MNDWI 阈值")
    minimum = 60 if opts.get("sensor") == "sentinel" else 90
    if spacing < minimum:
        raise ValueError(f"测线间距至少为 3 个像元（{minimum} 米）。")
    if not (0 <= coverage <= 100 and 1 <= tries <= 10 and -1 <= threshold <= 1):
        raise ValueError("最低有效率为 0～100%，每年尝试 1～10 景，MNDWI 阈值为 −1～1。")
    return spacing, coverage, tries, threshold


def _cached_mask(db, pid, sid, bbox, threshold, now):
    # 只复用相同版本、项目、产品、窗口和阈值下通过校验的掩膜。测线每次重新计算。
    key = json.dumps([1, pid, sid, bbox, threshold])
    hit = db.execute("select stamp,stats,png,tif from water_cache where query=?", (key,)).fetchone()
    if hit:
        stamp, stats, png, tif = hit
        return json.loads(stats), png, tif, stamp, "本机掩膜"
    stats, png, tif = water.extract(sid, bbox, threshold)
    stamp = now()
    with db:
        db.execute("insert or replace into water_cache values(?,?,?,?,?)",
                   (key, stamp, json.dumps(stats), png, tif))
        db.execute("delete from water_cache where rowid not in (select rowid from water_cache order by rowid desc limit 120)")
    return stats, png, tif, stamp, "联网提取"


def _analyze(rows, frames, notes):
    if not frames:
        return [], []
    fixed = fixed_width.measure(frames)
    notes.extend(fixed["notes"])
    if fixed["rows"]:
        notes.append("逐年配对变化为当年和基年均有效的各固定线总交长差值的中位数。配对线的数量和位置随年份变化。")
        notes.append("弯道处延伸的固定线可能交叉，局部取样密度会影响中位数。请结合测线分布图复核。")
    common = frames[0]["inside"].copy()
    for f in frames:
        common &= f["mask"] != 255
    valid = int(common.sum())
    coverage = 100 * valid / int(frames[0]["inside"].sum())
    if len(frames) > 1 and coverage < 80:
        notes.insert(0, f"入选各年共同有效率仅 {coverage:.2f}%，请按较短时段或更小范围复核。")
    widths = []
    for frame, row in zip(frames, rows):
        mask, axis, year = frame["mask"], frame["axis"], frame["year"]
        water_count = int(np.count_nonzero(common & (mask == 1)))
        total_water = int(np.count_nonzero(mask == 1))
        row["共同区水面_km2"] = water_count * frame["pixel"]**2 / 1e6 if valid else None
        row["共同区水面保留率_pct"] = round(100 * water_count / total_water, 3) if total_water else None
        row["共同有效率_pct"] = round(coverage, 3)
        lines = [l for l in fixed["rows"] if l["年份"] == year]
        comparable = [l["水面总交长_m"] for l in lines if l["全期可比"] == "是"]
        paired = [l["较基年变化_m"] for l in lines if l["较基年变化_m"] is not None]
        row["固定线基年"] = lines[0]["基年"] if lines else None
        row["与基年配对线数"] = len(paired)
        row["逐线变化中位数_m"] = _median(paired)
        row["全期可比线数"] = len(comparable)
        row["固定线总交长中位数_m"] = _median(comparable)
        for line in lines:
            line.update({"日期":frame["date"], "影像ID":frame["sid"], "水文来源":row["水文来源"], "坐标系":frame["crs"]})
        for i, s in enumerate(axis["sections"], 1):
            a, b = s["points"] or [(None,None),(None,None)]
            widths.append({"年份":year,"日期":frame["date"],"编号":f"N{i:03d}","沿程_m":s["chainage"],
                           "连续水宽_m":s["width"],"质量标记":s["flag"],"中心X":s["center"][0],"中心Y":s["center"][1],
                           "起点X":a[0],"起点Y":a[1],"终点X":b[0],"终点Y":b[1],
                           "坐标系":frame["crs"],"影像ID":frame["sid"],"水文来源":row["水文来源"]})
        for key in ("inside", "mask", "transform"):
            del frame[key]
    return fixed["rows"], widths


def run(db, pid, opts, search, daily, now, report, stopped):
    if not opts.get("only"):
        spacing, coverage, tries, threshold = _options(opts)
    bbox = hub._extent(opts.get("bbox"))
    first = geo._integer(opts.get("start"), "起始年")
    last = geo._integer(opts.get("end"), "终止年")
    count = last - first + 1
    def lookup(query):
        report(f"检索 {query['start'][:4]} 年影像目录", int(query["start"][:4])-first, count if opts.get("only") else count*2)
        result = search(query)
        db.commit()
        return result
    selected = scene_picker.select(opts, lookup, daily, stopped)
    candidates = selected.pop("rows")
    stats, notes = selected["stats"], selected["notes"]
    result = dict(selected, candidates=candidates, frames=[], rows=[], fixed=[], widths=[], attempts=[])
    if opts.get("only"):
        result["stopped"] = stopped()
        return result
    notes.append("按年内排序逐景检查，采用首个通过覆盖、同网格与主水体测宽检查的产品。共同区水面只计算入选各年均有效的像元。")
    frames, rows = result["frames"], result["rows"]
    base_grid, inside = None, None
    for i, stat in enumerate(stats):
        year = stat["年份"]
        choices = [r for r in candidates if r["年份"] == year][:tries]
        if not choices:
            continue
        stat["状态"] = "未处理" if stopped() else "未通过"
        for c in choices:
            if stopped():
                stat["状态"] = "未处理"
                break
            sid = c["影像ID"]
            report(f"{year} 年 · 检查第 {c['年内排序']} 景，共 {len(choices)} 景 · {c['日期']}", count+i, count*2)
            record = {"年份":year, "日期":c["日期"], "年内排序":c["年内排序"], "整景云量_pct":c["云量(%)"],
                      "范围有效率_pct":None, "处理结果":"", "掩膜来源":"", "获取时间":"", "影像ID":sid, "水文来源":c["水文来源"]}
            result["attempts"].append(record)
            try:
                st, png, tif, stamp, source = _cached_mask(db,pid,sid,bbox,threshold,now)
                rate = 100 * st["valid"] / st["total"]
                record.update({"范围有效率_pct":round(rate,3),"掩膜来源":source,"获取时间":stamp})
                if rate < coverage:
                    raise ValueError(f"范围有效率低于 {coverage:g}%")
                grid = (st["crs"], st["transform"], st["width"], st["height"])
                if base_grid and grid != base_grid:
                    raise ValueError("投影或像元网格与首个入选年份不一致")
                with MemoryFile(tif) as mem, mem.open(driver="GTiff",GEOREF_SOURCES="INTERNAL") as ds:
                    t, mask, epsg = ds.transform, ds.read(1), ds.crs.to_epsg()
                axis = river_axis.analyze(mask, t, spacing)
                valid_widths = [s["width"] for s in axis["sections"] if s["width"] is not None]
                if not valid_widths:
                    raise ValueError("主水体没有可测的完整法向线")
                if not frames:
                    with geo.rasterio.Env(PROJ_NETWORK="OFF"):
                        if (geo._wheel / "proj_data" / "proj.db").is_file():
                            geo.rasterio.env.set_proj_data_search_path(str(geo._wheel / "proj_data"))
                        inside = water._footprint(bbox, epsg, t, mask.shape)
                    base_grid = grid
                    notes.extend(axis["notes"])
            except (ValueError, OSError, geo.rasterio.errors.RasterioError) as exc:
                record["处理结果"] = str(exc)
                continue
            stat["状态"] = record["处理结果"] = "已采用"
            stat["说明"] = f"采用第 {c['年内排序']} 景（{c['日期']}）。" + stat["说明"]
            frames.append(dict(year=year, date=c["日期"], sid=sid, crs=st["crs"], pixel=st["pixel"],
                               provider=st["provider"], width=st["width"], height=st["height"],
                               transform=t, affine=list(t)[:6], axis=axis, mask=mask, inside=inside,
                               png=base64.b64encode(png).decode(), tif=base64.b64encode(tif).decode()))
            flags = []
            if rate < 80:
                flags.append("低覆盖")
            if len(valid_widths) < len(axis["sections"])*0.7:
                flags.append("缺失测线较多")
            if axis["main_pct"]<70:
                flags.append("主水体占比低")
            if sid.startswith("LE07") and c["日期"] >= "2003-05-31":
                flags.append("核查 L7 条带缺测")
            if "_T2_" in sid:
                flags.append("Tier 2 配准待核")
            rows.append({"年份":year,"日期":c["日期"],"平台":c["平台"],"范围有效率_pct":round(rate,3),
                         "单景水面_km2":st["area"],"主路径_km":round(axis["length"]/1000,4),
                         "主水体占比_pct":round(axis["main_pct"],3),"有效法线数":len(valid_widths),"法线总数":len(axis["sections"]),
                         "连续水宽中位数_m":_median(valid_widths),"站名":c.get("站名",""),
                         "流量(m³/s)":c.get("流量(m³/s)",""),"水文来源":c["水文来源"],
                         "复核":"、".join(flags) or "请核对主汊","影像ID":sid,"坐标系":st["crs"],
                         "产品来源":st["provider"],"掩膜SHA256":hashlib.sha256(tif).hexdigest()})
            break
        if stat["状态"] == "未通过":
            stat["说明"] = f"已尝试 {len(choices)} 景，详见逐景检查。" + stat["说明"]
    result["stopped"] = stopped()
    if rows:
        report("汇总共同有效区与固定测线", 2*count, 2*count)
        result["fixed"], result["widths"] = _analyze(rows, frames, notes)
        if len(rows)==1:
            notes.insert(0, "只有 1 个年份通过检查，可查看单期形态。跨年比较至少需要两个有效年份。")
    else:
        notes.insert(0, "没有可测年份。请查看逐年选景及逐景检查记录。")
    return result
