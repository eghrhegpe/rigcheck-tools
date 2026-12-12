"""比例/骨长自参照判据（P1 跨件一致性）。

对外部解剖公式一律不引：头长/肩长/头身比不进公式链（§二十.141）。
唯一判据是「同角色多件、同骨集、逐骨长相对中位数偏差」——纯比较，无外部权威。

用法（在 blender 内）:
    from core.proportions import ledger, group_deviations
    L = ledger(rig)                        # {bone: mm}
    dev = group_deviations({"a": L1, "b": L2, "c": L3}, tol=0.05)
"""
DEFAULT_TOL = 0.05
MIN_GROUP = 2


def ledger(rig, deform_only=True):
    """逐骨长台账（mm）。仅统计 use_deform 骨（Blender With-Empty-Groups 语义）。"""
    mw = rig.matrix_world
    out = {}
    for b in rig.data.bones:
        if deform_only and not b.use_deform:
            continue
        out[b.name] = ((mw @ b.tail_local) - (mw @ b.head_local)).length * 1000.0
    return out


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return 0.0
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def group_deviations(ledgers, tol=DEFAULT_TOL, min_group=MIN_GROUP):
    """ledgers: {piece_id: {bone: mm}} -> 逐件污染嫌疑骨。

    返回 dict:
      common_bones  : 所有件共有的骨数
      names_only    : {piece: sorted(only-here bones)}   命名不一致即骨架不同源
      per_piece     : {piece: {bone: (mm, median, dev), ...}}  只含 |dev| > tol
    """
    keys = list(ledgers)
    res = dict(common_bones=0, names_only={}, per_piece={})
    if len(keys) < min_group:
        res["why"] = "group_too_small(n=%d)" % len(keys)
        for k in keys:
            res["per_piece"][k] = {}
        return res
    sets = {k: set(ledgers[k]) for k in keys}
    common = set.intersection(*sets.values())
    res["common_bones"] = len(common)
    for k in keys:
        only = sorted(sets[k] - common)
        if only:
            res["names_only"][k] = only
    for k in keys:
        bad = {}
        for b in common:
            vals = [ledgers[j][b] for j in keys]
            med = _median(vals)
            if med <= 1e-9:
                continue
            dev = (ledgers[k][b] - med) / med
            if abs(dev) > tol:
                bad[b] = (round(ledgers[k][b], 2), round(med, 2), round(dev, 3))
        res["per_piece"][k] = bad
    return res


def severity(bad):
    """污染嫌疑骨的量级分级：>2x 为 CRIT，>0.5x 为 HIGH，其余 MED。"""
    out = {}
    for b, (v, med, dev) in bad.items():
        a = abs(dev)
        out[b] = "CRIT" if a >= 1.0 else ("HIGH" if a >= 0.5 else "MED")
    return out


# ── 截面周长（三围量具的唯一实现，§二十.150 口径）───────────────────────────
# 从 body_metrics 搬进来：它是"三围/腿长"的唯一量具，之前住在根级脚本里，
# 于是 proportion_rings 这类脚本继续用被废掉的 2π·max(r)，两套尺并行。
# 数学本体不动（逐位搬），body_metrics 只留薄包装。
DEFAULT_BAND = 0.05
DEFAULT_BINS = 72


def hull2d(pts):
    """凸包点序列（单调链）；与 hull_perim 同一套判定。pts 先按 1e-6 去重。"""
    pts = sorted(set((round(p[0], 6), round(p[1], 6)) for p in pts))
    if len(pts) < 3:
        return []

    def cr(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lo = []
    for p in pts:
        while len(lo) >= 2 and cr(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    up = []
    for p in reversed(pts):
        while len(up) >= 2 and cr(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def hull_perim(pts):
    h = hull2d(pts)
    if len(h) < 3:
        return 0.0
    return sum(((h[i][0] - h[(i + 1) % len(h)][0]) ** 2
                + (h[i][1] - h[(i + 1) % len(h)][1]) ** 2) ** 0.5 for i in range(len(h)))


def section_bins(pts, z, center=(0.01, 0.0), half=DEFAULT_BAND, nb=DEFAULT_BINS):
    """角分箱：±half 内的点按 5° 分箱取最大半径。返回 {bin: r}。

    为什么必须分箱：单薄切片在多壳件上会在 390..515 之间跳（同一件、相邻 20mm），
    因为某些角度没有顶点、凸包退化成一根弦。分箱要求每箱都有样本，读数随 z 单调。
    """
    import math
    bins = {}
    for p in pts:
        if abs(p[2] - z) > half:
            continue
        dx, dy = p[0] - center[0], p[1] - center[1]
        a = int((math.atan2(dy, dx) + math.pi) / (2 * math.pi) * nb) % nb
        r = math.hypot(dx, dy)
        if r > 0 and (a not in bins or r > bins[a]):
            bins[a] = r
    return bins


def section_poly(pts, z, **kw):
    """(x,y,z) 角分箱轮廓点，供画线用 —— 线画在哪，周长就是哪里的。"""
    import math
    center = kw.get("center", (0.01, 0.0))
    nb = kw.get("nb", DEFAULT_BINS)
    bins = section_bins(pts, z, **kw)
    if len(bins) < nb * 0.6:
        return []
    return [(bins[a] * math.cos(a * 2 * math.pi / nb) + center[0],
             bins[a] * math.sin(a * 2 * math.pi / nb), z) for a in sorted(bins)]


def section_girth(pts, z, **kw):
    """该高度的围长（凸包周长，mm 由调用方换）。点数不足 60% 箱 → None（不猜）。"""
    nb = kw.get("nb", DEFAULT_BINS)
    bins = section_bins(pts, z, **kw)
    if len(bins) < nb * 0.6:
        return None
    import math
    # 极坐标复原时不加回 centre：hull_perim 只看相对位置，平移不改变周长（旧实现亦如此）
    poly = [(bins[a] * math.cos(a * 2 * math.pi / nb),
             bins[a] * math.sin(a * 2 * math.pi / nb)) for a in bins]
    return hull_perim(poly)


def leg_section_girth(pts, z, center=None, half=DEFAULT_BAND, nb=36, min_cover=0.5):
    """单腿截面周长：按角度排序后相邻点直连。

    与 `section_girth` 的分工（2026-12-12 摸排后补）：
      · `section_girth` = 角分箱取最大半径 → 凸包，适合**全身多件**的腰围/臀围，
        点数多、截面接近凸；
      · 本函数 = 单腿薄切片，点数常只有 30–100，且腿截面非凸（膝窝、踝骨），
        凸包会把它当圆、分箱会被空箱卡住（实测 5 个模型里 3 个量不出来）。

    仍然借用同一份「角扇区覆盖」守卫：至少 `min_cover` 比例的扇区有样本，
    否则返回 0.0 —— 宁可说测不到，不拿半圈点凑一个假圆。
    """
    import math
    sub = [p for p in pts if abs(p[2] - z) <= half]
    if len(sub) < 6:
        return 0.0
    cx = center[0] if center else sum(p[0] for p in sub) / len(sub)
    cy = center[1] if center else sum(p[1] for p in sub) / len(sub)
    # 覆盖检查用角扇区，**连线用全部点**（不降采样）：
    # 箱子只在「够不够一圈」这一件事上说话；若拿箱内最大半径去重建轮廓，
    # 46 个点压成 36 个，凸起被抹平，周长会系统性偏小 8–15%（2026-12-12 实测）。
    sec = set()
    for p in sub:
        k = int((math.atan2(p[1] - cy, p[0] - cx) + math.pi) / (2 * math.pi) * nb) % nb
        sec.add(k)
    if len(sec) < nb * min_cover:
        return 0.0
    srt = sorted(sub, key=lambda p: math.atan2(p[1] - cy, p[0] - cx))
    per = 0.0
    for i in range(len(srt)):
        a, b = srt[i], srt[(i + 1) % len(srt)]
        per += math.hypot(a[0] - b[0], a[1] - b[1])
    return per
