"""分层抽样估计水体分类精度，沿固定测线核对岸位、河宽和迁移量。"""
from collections import defaultdict
from hashlib import sha256
import math
import random

import numpy as np

import hub


_COLUMNS = ("样点编号","日期","影像ID","坐标系","X","Y","参考类别")


def samples(frame, size=50):
    """各层简单随机无放回抽样。边界带取水陆相邻的两侧像元，缺测不参与判定。"""
    mask,t,sid = frame["mask"],frame["transform"],frame["sid"]
    if type(size) is not int or size<1:
        raise ValueError("每层样点数须为正整数。")
    if (mask.ndim!=2 or max(mask.shape)>1024 or not np.isin(mask,(0,1,255)).all()
            or not (mask!=255).any()):
        raise ValueError("请使用含有效像元的 0/1/255 单波段水体掩膜。")
    h,w = mask.shape
    padded = np.pad(mask.astype(np.uint8,copy=False),1,constant_values=255)
    valid = mask!=255
    edge = np.zeros(mask.shape,dtype=bool)
    for i in range(3):
        for j in range(3):
            if (i,j)!=(1,1):
                near = padded[i:i+h,j:j+w]
                edge |= valid & (near!=255) & (near!=mask)
    rng = random.Random(sid)
    points = []
    for label,region in (("水体内部",(mask==1)&~edge),("边界带",edge),("非水内部",(mask==0)&~edge)):
        ids = np.flatnonzero(region)
        for i in rng.sample(range(len(ids)),min(size,len(ids))):
            row,col = divmod(int(ids[i]),w)
            x,y = t @ (col+.5,row+.5)
            # 仅以产品与像元位置生成不含类别和层序的固定编号。
            code = sha256(f"{sid}|{frame['crs']}|{x}|{y}".encode()).hexdigest()[:16]
            points.append({"样点编号":"P"+code,"日期":frame["date"],"影像ID":sid,"坐标系":frame["crs"],
                           "X":x,"Y":y,"参考类别":"","分层":label,"层像元数":len(ids),"判定类别":int(mask[row,col])})
    return points


def blind(samples):
    """只保留定位及填报字段，以无类别信息的哈希编号打散各层。"""
    return [{k:p[k] if k!="参考类别" else "" for k in _COLUMNS}
            for p in sorted(samples,key=lambda p:p["样点编号"])]


def _metrics(points,labels):
    # 各层无放回简单随机抽样，按 TP、FP、FN、TN 顺序统计样本。
    cell = {(1,1):0,(1,0):1,(0,1):2,(0,0):3}
    strata = defaultdict(lambda:np.zeros(4))
    sizes = {}
    for p in points:
        sizes[p["分层"]] = p["层像元数"]
        strata[p["分层"]][cell[p["判定类别"],labels[p["样点编号"]]]] += 1
    total = sum(sizes.values())
    totals = sum(counts*sizes[h]/counts.sum() for h,counts in strata.items())
    result = {"日期":points[0]["日期"],"影像ID":points[0]["影像ID"],"样点数":len(points),"有效像元数":total}
    for key,count in zip(("真水体_TP","误判水体_FP","漏判水体_FN","真非水_TN"),totals):
        result[key+"_pct"] = round(100*float(count)/total,4)

    # 比率 R = 估计分子总量/估计分母总量。用每层残差 y−Rx 的样本方差线性化。
    ratios = {"水体精确率":([1,0,0,0],[1,1,0,0]),"水体召回率":([1,0,0,0],[1,0,1,0]),
              "水体IoU":([1,0,0,0],[1,1,1,0]),"水体F1":([2,0,0,0],[2,1,1,0]),
              "总体精度":([1,0,0,1],[1,1,1,1])}
    sampled = [(sizes[h],counts.sum(),counts) for h,counts in strata.items() if counts.sum()<sizes[h]]
    reasons = defaultdict(list)
    for name,(y,x) in ratios.items():
        den = float(totals @ x)
        ratio = float(totals @ y)/den if den else None
        result[name+"_pct"] = round(100*ratio,4) if den else None
        lo = hi = None
        if not den:
            reasons["分母为零"].append(name)
        elif not sampled:
            reasons["全查，无抽样误差"].append(name)
        elif any(n<2 for _,n,_ in sampled):
            reasons["非全查层样本不足 2 个"].append(name)
        else:
            residual = np.array(y) - ratio*np.array(x)
            variance = 0.
            for N,n,counts in sampled:
                mean = counts @ residual/n
                s2 = counts @ ((residual-mean)**2)/(n-1)
                variance += N**2*(1-n/N)*s2/n
            margin = 1.96*math.sqrt(variance)/den
            if margin<1e-14:
                reasons["样本方差为零"].append(name)
            else:
                lo,hi = round(100*max(0.,ratio-margin),4),round(100*min(1.,ratio+margin),4)
        result[name+"_下限95_pct"],result[name+"_上限95_pct"] = lo,hi
    result["区间说明"] = "。".join("、".join(names)+"因"+reason+"，区间留空" for reason,names in reasons.items()) or "分层线性化近似 95% 置信区间"
    return result


def score(samples,refs):
    """仅采用原抽样数据中的分层、权重和预测标签，按日期分别核验整期判读。"""
    index = {p["样点编号"]:p for p in samples}
    if not index or len(index)!=len(samples):
        raise ValueError("原始样点为空或编号重复，请重新抽样。")
    groups = defaultdict(list)
    for p in samples:
        groups[p["日期"]].append(p)
    labels = {}
    for n,row in enumerate(refs,2):
        if not all(k in row for k in _COLUMNS):
            raise ValueError("请保留盲判表中的原始列名并填写参考类别。")
        code = str(row["样点编号"]).strip()
        if code not in index or code in labels:
            raise ValueError(f"第{n}行样点编号重复或与本次抽样不符。")
        p = index[code]
        try:
            xy = tuple(float(str(row[k])) for k in ("X","Y"))
        except ValueError:
            raise ValueError(f"第{n}行坐标缺失或格式错误。") from None
        if (p["日期"]!=hub._day(row["日期"],f"第{n}行日期").isoformat()
                or p["影像ID"]!=row["影像ID"] or p["坐标系"]!=row["坐标系"]
                or xy!=(p["X"],p["Y"])):
            raise ValueError(f"第{n}行样点的日期、影像或坐标与原样点不一致。")
        value = row["参考类别"]
        if value is None or str(value).strip()=="":
            labels[code] = None
        elif (type(value) in (int,float) and value in (0,1)) or str(value).strip() in ("0","1"):
            labels[code] = int(value)
        else:
            raise ValueError(f"第{n}行参考类别须为 0（非水）或 1（水体）。")

    results = []
    for day,points in sorted(groups.items()):
        values = [labels[p["样点编号"]] for p in points if p["样点编号"] in labels]
        if not values:
            continue
        if len(values)!=len(points) or (None in values and any(v is not None for v in values)):
            raise ValueError(f"{day} 样点缺失或参考类别未填全，请核对该期全部 {len(points)} 个样点。")
        if None not in values:
            results.append(_metrics(points,labels))
    if not results:
        raise ValueError("请至少完整判读一期样点，参考类别填 0（非水）或 1（水体）。")
    return results


_ENDPOINTS = ("起点X","起点Y","终点X","终点Y")
_REFERENCES = ("左岸参考距离_m","右岸参考距离_m")


def _positions(rows,first,last):
    if first["crs"]!=last["crs"] or first["date"]>=last["date"]:
        raise ValueError("两期测线需采用同一投影，后期日期须晚于前期。")
    records = {}
    for period,frame in (("前期",first),("后期",last)):
        for line in rows:
            banks = [line.get(period+side+axis) for side in ("左岸","右岸") for axis in ("X","Y")]
            if any(v in (None,"") for v in banks):
                continue
            banks = [float(c) for c in banks]
            x,y,u,v = (float(line[k]) for k in _ENDPOINTS)
            length = math.hypot(u-x,v-y)
            if not 0<length<math.inf or not all(math.isfinite(c) for c in banks):
                raise ValueError("固定测线或预测岸线坐标异常。")
            dx,dy = (u-x)/length,(v-y)/length
            # 原坐标保留至毫米，投影回测线后以起点为距离零点。
            distances = []
            for a,b in (banks[:2],banks[2:]):
                d = (a-x)*dx+(b-y)*dy
                if abs((a-x)*dy-(b-y)*dx)>.001 or not -.001<=d<=length+.001:
                    raise ValueError("预测岸线偏离固定测线，请重新计算迁移。")
                distances.append(d)
            code = str(line.get("断面编号") or "").strip()
            key = (frame["date"],code)
            if not code or key in records or distances[0]==distances[1]:
                raise ValueError("固定测线编号缺失、重复或两岸重合。")
            prompt = {"日期":frame["date"],"影像ID":frame["sid"],"坐标系":frame["crs"],"断面编号":code,
                      **{k:round(float(line[k]),6) for k in _ENDPOINTS},"测线长度_m":round(length,6),
                      "左岸参考距离_m":"","右岸参考距离_m":""}
            records[key] = (prompt,distances,line)
    return records


def position_template(rows,first,last):
    """可测期次和测线的盲判表。两岸均填从固定起点沿测线量得的非负距离。"""
    return [prompt for prompt,_,_ in _positions(rows,first,last).values()]


def position_score(rows,first,last,refs):
    """按同日同线验证岸位和河宽。迁移量采用下游视角的左正右负约定。"""
    predictions = _positions(rows,first,last)
    seen,paired = set(),{}
    for i,r in enumerate(refs,2):
        if not all(k in r for k in ("日期","断面编号")):
            raise ValueError("请保留岸线判读表全部列名。")
        key = (hub._day(r["日期"],f"第{i}行日期").isoformat(),str(r["断面编号"]).strip())
        if key not in predictions or key in seen:
            raise ValueError(f"第{i}行测线缺少对应日期的预测或重复提交。")
        seen.add(key)
        template,distances,_ = predictions[key]
        if any(k not in r for k in template):
            raise ValueError("请保留岸线判读表全部列名。")
        if (any(r[k]!=template[k] for k in ("影像ID","坐标系")) or
                any(abs(hub._number(r[k],f"第{i}行{k}")-template[k])>1e-6 for k in (*_ENDPOINTS,"测线长度_m"))):
            raise ValueError(f"第{i}行影像、投影、端点或线长与原测线不一致。")
        blanks = [r[k] is None or not str(r[k]).strip() for k in _REFERENCES]
        if all(blanks):
            continue
        if any(blanks):
            raise ValueError(f"第{i}行请完整填写左右岸距离，或两者均留空。")
        left,right = (hub._number(r[k],f"第{i}行{k}") for k in _REFERENCES)
        if max(left,right)>template["测线长度_m"]:
            raise ValueError(f"第{i}行岸位超出测线长度。")
        if (left-right)*(distances[0]-distances[1])<=0:
            raise ValueError(f"第{i}行两岸重合或顺序错误，请核对起点和下游方向。")
        paired[key] = (left,right)
    if not paired:
        raise ValueError("请至少填写一条测线同日的左右岸参考距离。")

    details,errors = [],defaultdict(list)

    def record(day,code,name,model,reference,flag):
        error = model-reference
        errors[day,name].append(error)
        details.append({"日期":day,"断面编号":code,"指标":name,"预测值_m":round(model,3),
                        "参考值_m":round(reference,3),"误差_m":round(error,3),"质量标记":flag})

    for key,(_,distances,line) in predictions.items():
        if key not in paired:
            continue
        day,code = key
        left,right = paired[key]
        flag = line["质量标记"]
        record(day,code,"左岸水边线",distances[0],left,flag)
        record(day,code,"右岸水边线",distances[1],right,flag)
        record(day,code,"河宽",abs(distances[0]-distances[1]),abs(left-right),flag)
        prior = (first["date"],code)
        if day==last["date"] and prior in paired:
            sign = 1 if left>right else -1
            early = paired[prior]
            if (early[0]-early[1])*sign<=0:
                raise ValueError(f"测线 {code} 两期岸别顺序不一致。")
            for j,bank in enumerate(("左岸","右岸")):
                value = line.get(bank+"位移_m")
                if value not in (None,""):
                    delta = float(value)
                    if not math.isfinite(delta) or abs(delta-sign*(distances[j]-predictions[prior][1][j]))>.002:
                        raise ValueError(f"测线 {code} 两期岸位与迁移量不一致，请重新计算。")
                    record(first["date"]+" 至 "+day,code,bank+"迁移量",delta,sign*(paired[key][j]-early[j]),flag)
    summary = []
    for (day,name),e in errors.items():
        n = len(e)
        summary.append({"日期":day,"指标":name,"样本数":n,"Bias_m":round(math.fsum(e)/n,3),
                        "MAE_m":round(math.fsum(map(abs,e))/n,3),
                        "RMSE_m":round(math.sqrt(math.fsum(d*d for d in e)/n),3)})
    return dict(summary=summary,details=details)
