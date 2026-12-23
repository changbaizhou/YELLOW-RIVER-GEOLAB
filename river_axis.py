"""在单期米制水体掩膜上提取主骨架路径，量测局部法线的连续水宽。"""
import heapq
import math
import numpy as np


def _largest(wet):
    """对各行的连续水段按四邻域归并。角点接触不构成过水通道。"""
    rows, edges = np.where(np.diff(np.pad(wet, ((0, 0), (1, 1))), axis=1))
    runs = list(zip(rows[::2].tolist(), edges[::2].tolist(), edges[1::2].tolist()))
    if not runs:
        raise ValueError("范围内未检出水体。")
    labels = list(range(len(runs)))

    def root(i):
        while labels[i] != i:
            labels[i] = labels[labels[i]]
            i = labels[i]
        return i

    j = 0
    for i, (y, a, b) in enumerate(runs):
        while j < i and (runs[j][0] < y-1 or runs[j][0] == y-1 and runs[j][2] <= a):
            j += 1
        k = j
        while k < i and runs[k][0] == y-1 and runs[k][1] < b:
            labels[root(k)] = root(i)
            k += 1
    ids = [root(i) for i in range(len(runs))]
    sizes = np.bincount(ids, weights=edges[1::2]-edges[::2])
    main = int(sizes.argmax())
    out = np.zeros_like(wet)
    for key, (y, a, b) in zip(ids, runs):
        if key == main:
            out[y, a:b] = True
    return out


def _rules():
    """Zhang–Suen 两个子步的删除条件，邻域从北像元起顺时针编码。"""
    bits = np.arange(256) >> np.arange(8)[:, None] & 1
    n, _, e, _, s, _, w, _ = bits
    count = bits.sum(axis=0)
    transitions = (bits < np.roll(bits, -1, axis=0)).sum(axis=0)
    ok = (count >= 2) & (count <= 6) & (transitions == 1)
    return ok & ((e & s & (n | w)) == 0), ok & ((n & w & (e | s)) == 0)


def _skeleton(wet):
    """仅更新水体边缘。内层像元在与清除区相邻后加入候选。"""
    data = np.pad(wet.astype(np.uint8), 1)
    stride = data.shape[1]
    pixels = data.ravel()
    offsets = (-stride, 1-stride, 1, 1+stride, stride, stride-1, -1, -stride-1)
    border = np.flatnonzero(pixels)
    inner = np.ones(len(border), dtype=bool)
    for step in offsets[::2]:
        inner &= pixels[border+step] == 1
    border = border[~inner]
    rules = _rules()
    while True:
        changed = False
        for rule in rules:
            code = np.zeros(len(border), dtype=np.uint8)
            for k, step in enumerate(offsets):
                code |= pixels[border+step] << k
            remove = border[rule[code]]
            if len(remove):
                changed = True
                pixels[remove] = 0
                candidates = np.concatenate([border, *(remove+step for step in offsets[::2])])
                border = np.unique(candidates[pixels[candidates] == 1])
        if not changed:
            break
    return data


def _path(main):
    """以到岸距离估计骨架通行代价，优先宽阔路径并剔除短窄支路。"""
    skel = _skeleton(main)
    stride = skel.shape[1]
    pixels = skel.ravel()
    nodes = np.flatnonzero(pixels)
    if len(nodes) > 60000:
        raise ValueError("水体骨架过于复杂，请核对噪点、缩小范围或分段提取。")
    moves = [(i*stride+j, math.hypot(i,j)) for i in (-1,0,1) for j in (-1,0,1) if i or j]
    degree = sum(pixels[nodes+step] for step, _ in moves)
    tips = nodes[degree == 1]
    if len(tips) < 2:
        raise ValueError("水体骨架缺少两个明确端点，请选择连续河段。")
    # 横向、纵向依次传播最近非水像元的曼哈顿距离，用于路径选择、平滑与筛查。
    depth = np.pad(main.astype(np.int32), 1) * sum(skel.shape)
    for d in (depth,depth.T):
        idx = np.arange(d.shape[1],dtype=np.int32)
        d[:] = np.minimum.accumulate(d-idx,axis=1)+idx
        d[:] = np.minimum.accumulate((d+idx)[:,::-1],axis=1)[:,::-1]-idx
    depth = depth.ravel()

    def farthest(start):
        # 分汊绕岛时，优先连接岸距大、距离短的路径。以沿途岸距积分选择主干远端。
        queue = [(0., start)]
        dist, prev, score = {start: 0.}, {}, {start: 0.}
        while queue:
            d, u = heapq.heappop(queue)
            if d > dist[u]:
                continue
            for step, length in moves:
                v = u + step
                if not pixels[v]:
                    continue
                radius = int(depth[u])+int(depth[v])
                cost = d+length/radius
                if cost < dist.get(v, math.inf):
                    dist[v] = cost
                    score[v] = score[u]+length*radius
                    prev[v] = u
                    heapq.heappush(queue, (cost, v))
        return max(score, key=score.get), prev

    start, _ = farthest(int(tips[0]))
    end, prev = farthest(start)
    ids = [end]
    while ids[-1] != start:
        ids.append(prev[ids[-1]])
    # 由两端内缩至岸距达到路径中位数的一半，减小末端窄支路的影响。
    clearance = depth[ids]
    strong = np.flatnonzero(clearance >= .5*np.median(clearance))
    ids = ids[strong[0]:strong[-1]+1]
    if len(ids) < 6:
        raise ValueError("主路径不足 6 个骨架像元，难以判定沿程方向。")
    y, x = np.divmod(ids, stride)
    # 上一步在四周填充了一圈背景，使用原图左上角为坐标原点。
    path = np.column_stack((x, y)) - .5
    dx, dy = path[-1]-path[0]
    if (dx if abs(dx) >= abs(dy) else dy) < 0:
        path = path[::-1]
        ids.reverse()
    return path, depth[ids]


def _smooth(path, clearance):
    radius = min(12, len(path)//4, max(2, round(np.median(clearance))))
    weights = np.convolve(np.ones(radius+1), np.ones(radius+1)) / (radius+1)**2
    extended = np.pad(path, ((radius,radius),(0,0)), mode="reflect", reflect_type="odd")
    line = np.column_stack([np.convolve(v, weights, mode="valid") for v in extended.T])
    # 每半段距原像元中心的曼哈顿距离最多为 1 加两端最大位移。
    # 离岸不足三格时保留原骨架及邻点，避开窄汊与岛屿的平滑切角。
    safe = np.minimum.reduce((clearance[1:-1], clearance[:-2], clearance[2:]))
    limit = np.maximum(0, np.pad(safe.astype(float), 1)-2-1e-6)
    shift = line-path
    factor = np.minimum(1, limit/np.maximum(1e-9,np.abs(shift).sum(axis=1)))
    return path+factor[:,None]*shift, radius


def _banks(center, unit, mask, main):
    """法线按与每个网格边界的交点切分。只量取包含中心点的一段。"""
    h, w = mask.shape
    knots = [(np.arange(size+1)-p)/v for p, v, size in zip(center, unit, (w,h)) if abs(v)>1e-10]
    cuts = np.unique(np.round(np.concatenate(knots), 9))
    mids = (cuts[1:]+cuts[:-1])/2
    x, y = np.floor(center[:,None]+unit[:,None]*mids).astype(int)
    inside = (x>=0) & (x<w) & (y>=0) & (y<h)
    water = np.zeros(len(mids), dtype=bool)
    water[inside] = main[y[inside],x[inside]]
    i = np.searchsorted(cuts, 0., side="right")-1
    if i < 0 or i >= len(water) or not water[i]:
        return [], "中心偏离主水体"
    a = np.flatnonzero(~water[:i])
    b = np.flatnonzero(~water[i+1:])
    if not len(a) or not len(b):
        return [], "边界截断"
    left, right = a[-1], i+1+b[0]
    if not inside[left] or not inside[right]:
        return [], "边界截断"
    if mask[y[left],x[left]] == 255 or mask[y[right],x[right]] == 255:
        return [], "岸线缺测"
    if mask[y[left],x[left]] or mask[y[right],x[right]]:
        return [], "角点相接，岸线不明"
    lo, hi = cuts[left+1], cuts[right]
    if hi-lo < 2-1e-8:
        return [], "水宽不足两像元"
    if min(-lo,hi) < (hi-lo)*.2:
        return [], "两侧岸距悬殊"
    flag = "多段水体，仅量中心所在段" if water[:left].any() or water[right+1:].any() else "完整覆盖"
    return [center+unit*lo, center+unit*hi], flag


def analyze(mask, transform, spacing):
    """输入 1 水、0 非水、255 缺测的单景栅格，返回米制投影坐标及沿程水宽。"""
    if (not isinstance(mask, np.ndarray) or mask.ndim != 2 or not mask.size or max(mask.shape)>1024
            or not np.isin(mask, (0,1,255)).all()):
        raise ValueError("请提供每边不超过 1024 像元的单波段 0/1/255 水体掩膜。")
    t = transform
    if not hasattr(t, "a") or not all(map(math.isfinite,t)) or t.a<=0 or t.a!=-t.e or t.b or t.d:
        raise ValueError("需要北向上的米制正方形像元网格。")
    try:
        step = float(spacing)/t.a
        if not math.isfinite(step) or step<3:
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise ValueError(f"测线间距至少为 3 个像元（{3*t.a:g} 米）。") from exc
    main = _largest(mask==1)
    path, clearance = _path(main)
    line, radius = _smooth(path, clearance)
    distances = np.r_[0.,np.cumsum(np.linalg.norm(np.diff(line,axis=0),axis=1))]
    length = distances[-1]

    def xy(point):
        x, y = point
        return [round(float(t.c+t.a*x),3), round(float(t.f+t.e*y),3)]

    def at(d):
        return np.array([np.interp(d, distances, v) for v in line.T])

    sections = []
    count = max(1, int((length+1e-8)//step))
    if count > 3000:
        raise ValueError("法线超过 3000 条，请增大间距或缩小范围。")
    for pos in (length-(count-1)*step)/2 + step*np.arange(count):
        center = at(pos)
        window = min(radius+1, pos, length-pos)
        pre, post = center-at(pos-window), at(pos+window)-center
        direction = pre+post
        span = np.linalg.norm(direction)
        if window <= 0 or span < window*1.4 or pre@post <= 0:
            points, flag = [], "局部方向不明"
        else:
            normal = np.array([-direction[1],direction[0]]) / span
            points, flag = _banks(center, normal, mask, main)
            lo, hi = np.searchsorted(distances, [pos-window, pos+window])
            local = np.median(clearance[lo:hi+1])
            if points and any(np.linalg.norm(p-center) > 3*local for p in points):
                points, flag = [], "疑似沿支汊延伸"
        width = round(float(np.linalg.norm(points[1]-points[0])*t.a),3) if points else None
        sections.append(dict(chainage=round(float(pos*t.a),3), center=xy(center), width=width,
                             flag=flag, points=[xy(p) for p in points]))
    notes = [
        "最大四连通水体的骨架主路径经局部平滑，端点可能内缩。近东西向自西起、近南北向自北起，沿程起点随影像变化。",
        "法向水宽只统计中心所在的连续水段。岸线缺测、截断、方向不明、单侧岸距低于总长 20%、单侧交长超过局部骨架岸距中位数三倍或水宽不足两像元时留空。",
        "分汊、洲滩、相连坑塘和云影会影响主路径。跨期比较宜复核主汊位置、水情与固定测线。"
    ]
    share = 100*float(main.sum())/int((mask==1).sum())
    if share < 70:
        notes.append("最大连通水体占水体像元不足 70%，请复核河段断裂或其他相邻水体。")
    return dict(center=[xy(p) for p in line], length=round(float(length*t.a),3), sections=sections, notes=notes,
                main_pct=share)
