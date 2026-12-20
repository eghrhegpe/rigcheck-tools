# -*- coding: utf-8 -*-
"""扫掠读数的聚合与判词（唯一实现）。

一段扫掠跑完会得到一堆行：每行一件 × 一个角度，带 `p999`（条 0.999 分位拉伸比）、
`ratio`（单边最大比值）、`spike_rate`（尖刺边占比）、`class`（件分类）。

三档判词的坑都在这三条规则里，全部是"验证通过但东西已经坏"换来的（逐条见行内注释）：

1. **取最坏行按 `p999`，不按 `ratio`**：一条退化边能把某行 ratio 顶到 9× 而 p99.9 仍是 1.0，
   于是判词读到 1.0 判 OK。
2. **尖刺看该类全部行的最大值**，不看"p99.9 最坏的那一行"：否则 A 件 p99.9 高但尖刺 0、
   B 件 p99.9 一般但尖刺 2% 时，B 永远选不中，尖刺这道判据形同虚设。
3. **按类分开判**（skin / hair / cloth 各自的上限），不合并成单一布尔。

住在这里的理由与 `core/partclass` 相同：纯 dict/float 运算，却被 `import bpy` 的
`pose_sweep` 挡在 CI 门外。
"""
from __future__ import annotations

CLASS_ORDER = ("skin", "hair", "cloth")


def worst_rows(rows, key="ratio", k=5, klass_filter=None):
    """按读数取最坏的 k 行（同分时按件名稳定排序）。"""
    pool = [r for r in rows if klass_filter is None or r["class"] == klass_filter]
    return sorted(pool, key=lambda r: (-r[key], r["part"]))[:k]


def spike_max(rows, klass):
    """该类别里**全部行**的最高尖刺占比。"""
    v = 0.0
    for r in rows:
        if r["class"] != klass:
            continue
        v = max(v, float(r.get("spike_rate", 0.0) or 0.0))
    return v


def verdict(rows, limits, spike_limits=None):
    """三档取最坏，返回 `(worst dict, 判词)`；`spike_limits` 可选 `{class: 上限占比}`。"""
    worst = {}
    for c in CLASS_ORDER:
        top = worst_rows(rows, key="p999", k=1, klass_filter=c)
        worst[c] = top[0] if top else None
    sp_lim = spike_limits or {}
    bad = [c for c in CLASS_ORDER
           if worst[c] and (worst[c]["p999"] > limits[c]
                            or (c in sp_lim and spike_max(rows, c) > sp_lim[c]))]
    return worst, ("FAIL " + "+".join(b.upper() for b in bad) if bad else "OK")


def refine_plan(rows, xs, zs, *, top_k=3, max_points=24):
    """从粗网格结果生成自适应加密点（纯函数，唯一实现）。

    输入：粗扫 `rows`、粗网格轴 `xs`/`zs`；每个风险种子取该类的 p99.9 最坏行
    （skin/hair/cloth 分开，避免某类被退化尖峰挤掉）。在种子格与相邻粗格之间取
    半程中点，生成轴向中点 + 对角中点，保持原始网格边界不越界；去重、限量后返回
    确定性顺序的 `[(bone, x, z), ...]`。默认 `max_points<=0` 不加密。
    """
    if not rows or int(max_points) <= 0:
        return []
    xs_u = sorted({float(v) for v in xs})
    zs_u = sorted({float(v) for v in zs})
    if not xs_u or not zs_u:
        return []

    valid = []
    for r in rows:
        if not isinstance(r, dict) or not all(k in r for k in ("bone", "part", "class")):
            continue
        if r.get("class") not in CLASS_ORDER:
            continue
        try:
            float(r["x"]); float(r["z"]); float(r["p999"])
        except (KeyError, TypeError, ValueError):
            continue
        valid.append(r)
    if not valid:
        return []

    def _key(r):
        return (str(r.get("bone", "")), round(float(r.get("x", 0.0)), 6),
                round(float(r.get("z", 0.0)), 6))

    existing = {_key(r) for r in valid}
    seeds = []
    seen_seed = set()
    for c in CLASS_ORDER:
        for r in worst_rows(valid, key="p999", k=max(0, int(top_k)), klass_filter=c):
            k = _key(r)
            if k not in seen_seed:
                seen_seed.add(k)
                seeds.append(r)
    if not seeds:
        return []

    def _mids(vals, v):
        i = min(range(len(vals)), key=lambda j: abs(vals[j] - v))
        if abs(vals[i] - v) > 1e-6:
            return []
        out = []
        for j in (i - 1, i + 1):
            if 0 <= j < len(vals):
                mid = 0.5 * (v + vals[j])
                if abs(mid - v) > 1e-9 and abs(mid - vals[j]) > 1e-9:
                    out.append(mid)
        return sorted(set(out))

    plan = []
    planned = set()
    for r in seeds:
        bone = str(r.get("bone", ""))
        ax, az = float(r["x"]), float(r["z"])
        xm = _mids(xs_u, ax)
        zm = _mids(zs_u, az)
        if not xm and not zm:
            continue
        cand = []
        cand.extend((mx, az) for mx in xm)
        cand.extend((ax, mz) for mz in zm)
        cand.extend((mx, mz) for mx in xm for mz in zm)
        cand = sorted(set(cand),
                      key=lambda p: (round(abs(p[0] - ax) + abs(p[1] - az), 6), p[0], p[1]))
        for x, z in cand:
            k = (bone, round(x, 6), round(z, 6))
            if k in existing or k in planned:
                continue
            planned.add(k)
            plan.append(k)
            if len(plan) >= int(max_points):
                return plan
    return plan
