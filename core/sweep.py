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

import math

from core.metrics import SPIKE_RATE_MAX as _SPIKE_RATE_MAX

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


def _number(value, default=None):
    if isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _clean_axes(values):
    out = set()
    for v in values or ():
        x = _number(v)
        if x is not None:
            out.add(float(x))
    return sorted(out)


def _clean_risk_rows(rows):
    out = []
    for r in rows or ():
        if not isinstance(r, dict) or not all(k in r for k in ("bone", "part", "class")):
            continue
        if r.get("class") not in CLASS_ORDER:
            continue
        x = _number(r.get("x"))
        z = _number(r.get("z"))
        p999 = _number(r.get("p999"))
        spike = _number(r.get("spike_rate", 0.0), 0.0)
        if x is None or z is None or p999 is None:
            continue
        ratio = _number(r.get("ratio", p999), p999)
        out.append({"bone": str(r["bone"]), "part": str(r["part"]),
                    "class": r["class"], "x": float(x), "z": float(z),
                    "p999": float(p999), "ratio": float(ratio),
                    "spike_rate": float(spike)})
    return out


def _split_budget(total, fracs):
    total = int(total)
    n = len(fracs)
    if total <= 0:
        return [0] * n
    fs = [max(0.0, _number(f, 0.0) or 0.0) for f in fracs]
    s = sum(fs)
    if s <= 0.0:
        fs = [1.0 / n] * n
        s = 1.0
    raw = [total * f / s for f in fs]
    base = [int(math.floor(v)) for v in raw]
    rem = total - sum(base)
    order = sorted(range(n), key=lambda i: (-(raw[i] - base[i]), i))
    for i in order[:rem]:
        base[i] += 1
    return base


def _pose_key(bone, x, z):
    return (str(bone), round(float(x), 6), round(float(z), 6))


def _axis_mids(vals, v):
    i = min(range(len(vals)), key=lambda j: abs(vals[j] - v))
    if abs(vals[i] - v) > 1e-6:
        return []
    out = []
    for j in (i - 1, i + 1):
        if 0 <= j < len(vals):
            mid = 0.5 * (v + vals[j])
            if abs(mid - v) > 1e-9 and abs(mid - vals[j]) > 1e-9:
                out.append(round(mid, 6))
    return sorted(set(out))


def _adjacent_candidates(xs, zs, bone, ax, az):
    xm = _axis_mids(xs, ax)
    zm = _axis_mids(zs, az)
    if not xm and not zm:
        return []
    cand = []
    cand.extend((mx, az) for mx in xm)
    cand.extend((ax, mz) for mz in zm)
    cand.extend((mx, mz) for mx in xm for mz in zm)
    return [(str(bone), round(float(x), 6), round(float(z), 6))
            for x, z in sorted(set(cand),
                               key=lambda p: (round(abs(p[0] - ax) + abs(p[1] - az), 6),
                                              p[0], p[1]))]


def _lattice(xs, zs, bones):
    xm = [0.5 * (xs[i] + xs[i + 1]) for i in range(len(xs) - 1)]
    zm = [0.5 * (zs[i] + zs[i + 1]) for i in range(len(zs) - 1)]
    xa = sorted(set(xs) | {round(v, 6) for v in xm})
    za = sorted(set(zs) | {round(v, 6) for v in zm})
    grid = {(round(x, 6), round(z, 6)) for x in xs for z in zs}
    out = []
    for bone in sorted(bones):
        for x in xa:
            for z in za:
                if (round(x, 6), round(z, 6)) in grid:
                    continue
                out.append((str(bone), round(float(x), 6), round(float(z), 6)))
    return out


def _risk_map(clean_rows, limits, spike_limits):
    limits = limits if isinstance(limits, dict) else {}
    spike_limits = spike_limits if isinstance(spike_limits, dict) else {}
    agg = {}
    class_max_p = {c: 0.0 for c in CLASS_ORDER}
    for r in clean_rows:
        pose = _pose_key(r["bone"], r["x"], r["z"])
        c = r["class"]
        slot = agg.setdefault((pose, c), {"p999": 0.0, "ratio": 0.0, "spike_rate": 0.0})
        slot["p999"] = max(slot["p999"], r["p999"])
        slot["ratio"] = max(slot["ratio"], r["ratio"])
        slot["spike_rate"] = max(slot["spike_rate"], r["spike_rate"])
        class_max_p[c] = max(class_max_p[c], r["p999"])
    risk = {}
    for (pose, c), slot in agg.items():
        plim = _number(limits.get(c))
        if plim is not None and plim > 0:
            p_term = slot["p999"] / plim
        else:
            p_term = (slot["p999"] / class_max_p[c]) if class_max_p[c] > 0 else 0.0
        slim = _number(spike_limits.get(c))
        if slim is None or slim <= 0:
            slim = _SPIKE_RATE_MAX
        s_term = slot["spike_rate"] / slim
        risk[(pose, c)] = max(p_term, s_term) + 0.20 * min(p_term, s_term)
    return risk


def _refine_queues(risk, xs, zs, bones, top_k, grid_poses):
    queues = {}
    for c in CLASS_ORDER:
        items = {}
        ranked = sorted(
            [(score, pose) for (pose, cc), score in risk.items()
             if cc == c and pose in grid_poses and score > 0.0],
            key=lambda sp: (-sp[0], sp[1][0], sp[1][1], sp[1][2]))[:max(0, int(top_k))]
        bone_set = set(bones)
        for score, pose in ranked:
            for cand in _adjacent_candidates(xs, zs, pose[0], pose[1], pose[2]):
                if cand[0] not in bone_set:
                    continue
                dist = abs(cand[1] - pose[1]) + abs(cand[2] - pose[2])
                prev = items.get(cand)
                if prev is None or (score, -dist) > prev:
                    items[cand] = (score, -dist)
        queues[c] = sorted([(prio, -dist, b, x, z) for (b, x, z), (prio, dist) in items.items()],
                           key=lambda it: (-it[0], math.fabs(it[1]), it[2], it[3], it[4]))
    return queues


def _gradient_queues(risk, xs, zs, bones, planned):
    queues = {}
    for c in CLASS_ORDER:
        items = {}
        for bone in sorted(bones):
            def field(x, z):
                return risk.get((_pose_key(bone, x, z), c), 0.0)
            for i in range(len(xs) - 1):
                x1, x2 = xs[i], xs[i + 1]
                mx = round(0.5 * (x1 + x2), 6)
                for z in zs:
                    prio = abs(field(x2, z) - field(x1, z))
                    if prio > 1e-12:
                        key = (str(bone), mx, round(float(z), 6))
                        if key not in planned:
                            items[key] = max(items.get(key, 0.0), prio)
            for j in range(len(zs) - 1):
                z1, z2 = zs[j], zs[j + 1]
                mz = round(0.5 * (z1 + z2), 6)
                for x in xs:
                    prio = abs(field(x, z2) - field(x, z1))
                    if prio > 1e-12:
                        key = (str(bone), round(float(x), 6), mz)
                        if key not in planned:
                            items[key] = max(items.get(key, 0.0), prio)
            for i in range(len(xs) - 1):
                for j in range(len(zs) - 1):
                    vals = [field(xs[i], zs[j]), field(xs[i + 1], zs[j]),
                            field(xs[i], zs[j + 1]), field(xs[i + 1], zs[j + 1])]
                    prio = max(vals) - min(vals)
                    if prio > 1e-12:
                        key = (str(bone), round(0.5 * (xs[i] + xs[i + 1]), 6),
                               round(0.5 * (zs[j] + zs[j + 1]), 6))
                        if key not in planned:
                            items[key] = max(items.get(key, 0.0), prio)
        queues[c] = sorted([(prio, 0.0, b, x, z) for (b, x, z), prio in items.items()],
                           key=lambda it: (-it[0], it[1], it[2], it[3], it[4]))
    return queues


def _select_stage(queues, budget, planned, quotas, used):
    budget = max(0, int(budget))
    if budget <= 0:
        return []
    selected = []

    def consume(allow_spill):
        pos = {c: 0 for c in CLASS_ORDER}
        while len(selected) < budget:
            moved = False
            for c in CLASS_ORDER:
                if not allow_spill and used[c] >= quotas[c]:
                    continue
                q = queues.get(c, [])
                while pos[c] < len(q):
                    _prio, _tie, bone, x, z = q[pos[c]]
                    pos[c] += 1
                    key = _pose_key(bone, x, z)
                    if key in planned:
                        continue
                    planned.add(key)
                    used[c] += 1
                    selected.append(key)
                    moved = True
                    break
                if len(selected) >= budget:
                    break
            if not moved:
                break

    consume(False)
    if len(selected) < budget:
        consume(True)
    return selected


def _cell_centers(xs, zs, bones):
    xm = [round(0.5 * (xs[i] + xs[i + 1]), 6) for i in range(len(xs) - 1)]
    zm = [round(0.5 * (zs[i] + zs[i + 1]), 6) for i in range(len(zs) - 1)]
    return [(str(b), x, z) for b in sorted(bones) for x in xm for z in zm]


def _pick_explore(lattice, planned, count, xs, zs):
    count = max(0, int(count))
    if count <= 0 or not lattice:
        return []
    span_x = (max(xs) - min(xs)) or 1.0
    span_z = (max(zs) - min(zs)) or 1.0
    remaining = [p for p in lattice if _pose_key(*p) not in planned]
    selected = []
    for _ in range(count):
        if not remaining:
            break
        best = None
        best_d = -1.0
        best_tie = None
        for p in remaining:
            bone, x, z = p
            same = [(px, pz) for (pb, px, pz) in planned if pb == bone]
            if not same:
                d = 1.0
            else:
                d = min(((x - px) / span_x) ** 2 + ((z - pz) / span_z) ** 2
                        for px, pz in same)
            tie = (bone, x, z)
            if d > best_d + 1e-12 or (abs(d - best_d) <= 1e-12
                                      and (best_tie is None or tie < best_tie)):
                best = p
                best_d = d
                best_tie = tie
        if best is None:
            break
        key = _pose_key(*best)
        planned.add(key)
        selected.append(key)
        remaining.remove(best)
    return selected


def refine_plan_risk(rows, xs, zs, *, top_k=3, max_points=24, limits=None,
                     spike_limits=None, refine_frac=0.60, gradient_frac=0.25,
                     explore_frac=0.15):
    """第二代风险搜索规划：按姿态聚合 + 分类公平配额 + 混合三阶段。

    阶段预算按 `refine_frac / gradient_frac / explore_frac` 分配（默认 60/25/15）：
    1. refine：按姿态聚合各类风险（p99.9 与尖刺相对门限的较大归一化风险），
       每类取不同姿态的 Top K，避免多部件重复占用名额；
    2. gradient：相邻粗格风险差最大的轴向/单元中点；
    3. explore：远离已选加密点的空格，做确定性最远点探索。
    分类配额先按总预算均分（余数给 CLASS_ORDER 靠前类），阶段内轮询抽取；
    某类无候选时剩余预算再溢出给其它类。所有坐标/读数必须是有限数值。
    """
    budget = int(_number(max_points, 0) or 0)
    if budget <= 0:
        return []
    xs_u = _clean_axes(xs)
    zs_u = _clean_axes(zs)
    if len(xs_u) < 2 or len(zs_u) < 2:
        return []
    clean = _clean_risk_rows(rows)
    if not clean:
        return []
    bones = sorted({r["bone"] for r in clean})
    if not bones:
        return []
    grid_poses = {_pose_key(b, x, z) for b in bones for x in xs_u for z in zs_u}
    risk = _risk_map(clean, limits, spike_limits)
    stage_budget = _split_budget(budget, (refine_frac, gradient_frac, explore_frac))
    quotas = {c: budget // len(CLASS_ORDER) + (1 if i < budget % len(CLASS_ORDER) else 0)
              for i, c in enumerate(CLASS_ORDER)}
    used = {c: 0 for c in CLASS_ORDER}
    planned = set()
    plan = []

    rq = _refine_queues(risk, xs_u, zs_u, bones, top_k, grid_poses)
    plan.extend(_select_stage(rq, stage_budget[0], planned, quotas, used))
    gq = _gradient_queues(risk, xs_u, zs_u, bones, planned)
    plan.extend(_select_stage(gq, stage_budget[1], planned, quotas, used))
    lattice = _lattice(xs_u, zs_u, bones)
    centers = _cell_centers(xs_u, zs_u, bones)
    plan.extend(_pick_explore(centers, planned, stage_budget[2], xs_u, zs_u))
    if len(plan) < budget:
        plan.extend(_pick_explore(lattice, planned, budget - len(plan), xs_u, zs_u))
    return plan[:budget]


def _vdc(n, base):
    f = 0.0
    denom = 1.0
    while n > 0:
        denom *= base
        f += (n % base) / denom
        n //= base
    return f


def uniform_refine_plan(rows, xs, zs, *, max_points=24):
    """同预算均匀补点对照：粗格加密点按二维 Halton 低差异序列分层、按骨轮询选取。"""
    budget = int(_number(max_points, 0) or 0)
    if budget <= 0:
        return []
    xs_u = _clean_axes(xs)
    zs_u = _clean_axes(zs)
    if len(xs_u) < 2 or len(zs_u) < 2:
        return []
    clean = _clean_risk_rows(rows)
    if not clean:
        return []
    bones = sorted({r["bone"] for r in clean})
    lattice = _lattice(xs_u, zs_u, bones)
    xa = sorted({p[1] for p in lattice})
    za = sorted({p[2] for p in lattice})
    ix = {v: i for i, v in enumerate(xa)}
    iz = {v: i for i, v in enumerate(za)}
    by_bone = {b: [] for b in bones}
    for p in lattice:
        b, x, z = p
        score = 0.5 * _vdc(ix[x] + 1, 2) + 0.5 * _vdc(iz[z] + 1, 3)
        by_bone[b].append((round(score, 9), x, z))
    for b in bones:
        by_bone[b].sort(key=lambda t: (t[0], t[1], t[2]))
    out = []
    pos = {b: 0 for b in bones}
    while len(out) < budget:
        moved = False
        for b in bones:
            if pos[b] < len(by_bone[b]):
                _s, x, z = by_bone[b][pos[b]]
                pos[b] += 1
                out.append((b, x, z))
                moved = True
            if len(out) >= budget:
                break
        if not moved:
            break
    return out
