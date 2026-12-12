# -*- coding: utf-8 -*-
"""weight_ops.py — 权重链共用算子（不 import bpy 的部分可单测，2026-12-10 三十八轮）

为什么存在：`.work/upstream4` 里 12 个改权脚本，每个都自己抄了一遍「读权重 / 写权重 /
建邻接 / 并查集分岛 / 骨段距离 / 岛内平滑」。抄出来的不是风格问题，是**口径漂移**：
  · `segd()` 六份实现，`smooth` 的自权重一会儿 0.6/0.4 一会儿 0.8/0.2，没人记得为什么；
  · `island_skin` 与 `collar_glue` 的平滑终止条件写法不同（一个回写 dict，一个换列表）；
  · 改一个 bug 要改六处，改漏的那处就是下一轮的红。
所以抽成一份，参数显式化：自权重、迭代次数、下限都由调用方给，算子本身不变。

用法（bpy 侧）：
    import sys; sys.path.insert(0, "<repo>/_rigcheck")
    from weight_ops import objects_by_prefix, vertex_weights, apply_weights, adjacency, islands, smooth

纯函数（不碰 bpy，可直接在系统 python 下单测）：`islands` / `smooth` / `objects_by_prefix`
/ `normalize`；`vertex_weights` / `apply_weights` / `bone_segments` 需要传 bpy 对象。
"""
from __future__ import annotations

from collections import defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import require_hits, seg_dist  # noqa: F401  （seg_dist 是本仓唯一实现）

WEIGHT_FLOOR = 1e-4


# ── 选择器 ───────────────────────────────────────────────────────────────────
def objects_by_prefix(objs, prefixes, where="", strict=True, min_verts=1):
    """按前缀筛网格对象；筛到 0 个默认直接失败（EMPTY-MATCH）。

    这一条是为了把「改名后循环静默跑空」按死在源头：凌波身上犯过三次
    （`torso_only` 的 Gisou、`island_skin` 的 R=0.05、旧 zone 规则）。
    """
    got = [o for o in objs
           if getattr(o, "type", "") == "MESH"
           and len(o.data.vertices) >= min_verts
           and any(o.name.startswith(p) for p in prefixes)]
    if strict:
        require_hits("prefixes %r" % (list(prefixes),), got, where)
    return got


# ── 拓扑 ─────────────────────────────────────────────────────────────────────
def adjacency(me):
    """网格 → 每顶点邻接表（list[set]）。"""
    nbr = [set() for _ in range(len(me.vertices))]
    for e in me.edges:
        a, b = e.vertices
        nbr[a].add(b)
        nbr[b].add(a)
    return nbr


def islands(n, edges):
    """并查集分岛 → {根: [顶点下标...]}（下标升序，稳定）。"""
    par = list(range(n))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            par[ra] = rb
    out = defaultdict(list)
    for i in range(n):
        out[find(i)].append(i)
    return dict(out)


# ── 权重 ─────────────────────────────────────────────────────────────────────
def normalize(w, floor=WEIGHT_FLOOR):
    s = sum(w.values())
    if s <= 0:
        return {}
    return {b: v / s for b, v in w.items() if v / s >= floor}


def smooth(W, nbr, iters, self_w=0.8, floor=WEIGHT_FLOOR, subset=None):
    """岛内/件内平滑：`self_w * 自身 + (1-self_w) * 邻居均值`，再归一。

    W: list[dict[骨, 权重]]；nbr: list[set]；subset: 只平滑这些下标（None=全部）。
    只允许在同一连通块内平滑——跨件平滑是把布权串给皮（实测 cloth 2.60→14.60×）。
    """
    idx = list(range(len(W))) if subset is None else list(subset)
    for _ in range(max(0, iters)):
        NW = {i: W[i] for i in idx}
        for i in idx:
            ac = defaultdict(float)
            c = 0
            for j in nbr[i]:
                for b, w in W[j].items():
                    ac[b] += w
                c += 1
            if not c:
                continue
            ac = {b: w / c for b, w in ac.items()}
            mix = {b: self_w * W[i].get(b, 0.0) + (1.0 - self_w) * ac.get(b, 0.0)
                   for b in set(W[i]) | set(ac)}
            NW[i] = normalize(mix, floor)
        for i, v in NW.items():
            W[i] = v
    return W


def bone_names(arm):
    """骨架骨名集合：**判影响数只能用这个**。

    2026-12-10 芭芭拉实测：MMD 件带 `mmd_edge_scale`（每顶点恒 0.5）/`mmd_vertex_order`
    这种元数据顶点组，按"全部顶点组"数影响会把它们当骨——38,281 顶点里 15,069 被误报
    超过 4 影响，`weight_prune4` 随之把这个常数 0.5 挤进前 4、把一根真骨踢掉，
    于是"裁完更合规、形变更差"（60° 时最大 24.5mm）。按骨名过滤后真实 over4 = 0。
    """
    return {b.name for b in arm.data.bones} if arm else set()


def armature_of(ob):
    """对象绑定的骨架（取第一个 ARMATURE 修改器）；没有返回 None。"""
    for m in ob.modifiers:
        if m.type == 'ARMATURE' and m.object is not None:
            return m.object
    return None


def vertex_weights(ob, floor=WEIGHT_FLOOR):
    """对象 → list[dict[骨名, 权重]]（按下标对齐，空组丢弃）。"""
    gi = {g.index: g.name for g in ob.vertex_groups}
    return [{gi[g.group]: float(g.weight) for g in v.groups if g.weight > floor}
            for v in ob.data.vertices]


def apply_weights(ob, W, floor=WEIGHT_FLOOR):
    """list[dict] → 写回对象的顶点组（先清空，再按首次出现顺序建组）。"""
    for g in list(ob.vertex_groups):
        ob.vertex_groups.remove(g)
    gs = {}
    for i, w in enumerate(W):
        for b, v in w.items():
            if v < floor:
                continue
            if b not in gs:
                gs[b] = ob.vertex_groups.new(name=b)
            gs[b].add([i], v, 'REPLACE')
    return len(gs)


def blend_toward(ob, pts, proxy_pts, proxy_W, R, BL, floor=WEIGHT_FLOOR):
    """把「距代理 <R」的顶点按代理的骨分布混入 BL（领口贴袖这类薄带的通用算子）。

    返回命中顶点数。R 是**本算子唯一需要按资产调**的参数；命中 0 时应由调用方报
    EMPTY-BAND，而不是当成"没事发生"。
    """
    from mathutils import kdtree
    kd = kdtree.KDTree(len(proxy_pts))
    for i, q in enumerate(proxy_pts):
        kd.insert(q, i)
    kd.balance()
    W = vertex_weights(ob)
    hit = 0
    for i, p in enumerate(pts):
        prox = defaultdict(float)
        found = False
        for _co, j, _d in kd.find_range(p, R):
            found = True
            for b, w in proxy_W[j].items():
                prox[b] += w
        if not found:
            continue
        tgt = normalize(dict(prox), floor)
        cur = normalize(W[i], floor)
        mix = {b: v * (1.0 - BL) for b, v in cur.items()}
        for b, v in tgt.items():
            mix[b] = mix.get(b, 0.0) + v * BL
        W[i] = normalize(mix, floor)
        hit += 1
    return W, hit
