# -*- coding: utf-8 -*-
"""saliency.py — 表面测地显著度内核（纯 numpy，无 bpy 依赖）

为什么要有（2026-12-10，ADR §二十.65 十九补之后）：
  `finger_count` 的测地场、G6 的尖刺判据都在说「这块网格凸出来了」，但没人回答
  **这个凸起是结构还是噪声**。三角噪声是孤立的单点尖刺（邻域一圈几乎没位移），
  真结构（指尖/耳尖/褶脊/角尖）在测地场上是一整片连续的高深度区域，尖点只是它的顶。
  把两者分开，G6 报「21 条坏边」时才能说清哪些是必须修的，哪些是本来就该尖的。

四件东西，全部可单测：
  1. `build_adj(E, L)`      边索引 → 邻接表（带边长）
  2. `field(V, E, seeds)`   多源 Dijkstra → 每点到种子的表面距离 `d` + 父指针
  3. `local_maxima(...)`    测地局部极大 + 突出度 + 深度阈值 → 结构点
  4. `classify_edges(...)`  把一批「坏边」按离结构点的环数分成 structural / noise

口径边界：显著度只看表面几何，不看权重、不看视角；测地场对**分裂岛**敏感（glb 复导
会把网格拆成三点小岛，实测 1192 个分量），所以只在 blend 原网格上算。
"""
from __future__ import annotations

import heapq

import numpy as np

PROM_MIN = 0.004          # 结构点突出度下限 4 mm（与 finger_count 同口径）
DEPTH_FRAC = 0.35         # 结构点深度下限：<0.35×最远的多半是腕环一类的浅起伏
SEED_BAND = 0.006         # 种子带：离锚点 6 mm 内的顶点直接记 0（跨岛也能落种）
RINGS = 2                 # 「附着在结构上」的判定环数


def build_adj(E, L=None, V=None, weld=0.0):
    """边索引 (E,2) → 邻接表 {顶点: [(邻点, 边长), ...]}。

    `weld>0` 时按空间哈希把**重合顶点**（距离 ≤ weld）补成 0 长边：glb 复导会把网格
    按 UV/法线拆成三点小岛，不焊回去测地场只在岛内跑（koharu engine 实测 1192 个分量）。
    """
    adj = {}
    if L is None:
        L = np.ones(len(E))
    for (a, b), l in zip(E, L):
        adj.setdefault(int(a), []).append((int(b), float(l)))
        adj.setdefault(int(b), []).append((int(a), float(l)))
    if weld and V is not None and len(V):
        V = np.asarray(V)
        cell = {}
        key = lambda p: tuple(int(np.floor(x / weld)) for x in p)
        for i, p in enumerate(V):
            cell.setdefault(key(p), []).append(i)
        for i, p in enumerate(V):
            k = key(p)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        for j in cell.get((k[0] + dx, k[1] + dy, k[2] + dz), ()):
                            if j <= i:
                                continue
                            if float(np.linalg.norm(V[j] - p)) <= weld:
                                adj.setdefault(i, []).append((j, 0.0))
                                adj.setdefault(j, []).append((i, 0.0))
    return adj


def field(V, E, seeds, weld=0.0):
    """多源 Dijkstra：返回 (d, par)。`seeds` 是顶点索引列表，d 为表面距离。

    逐连通分量落种由调用方负责（见 `seeds_by_component`），这样 glb 拆岛时不会只剩
    一个岛可达。
    """
    V = np.asarray(V)
    adj = build_adj(E, np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1) if len(E) else None,
                    V=V, weld=weld)
    d = np.full(len(V), 1e9)
    par = [-1] * len(V)
    h = []
    for s in seeds:
        d[s] = 0.0
        h.append((0.0, int(s)))
    heapq.heapify(h)
    while h:
        du, u = heapq.heappop(h)
        if du > d[u] + 1e-12:
            continue
        for w, l in adj.get(u, ()):
            nd = du + l
            if nd < d[w] - 1e-12:
                d[w] = nd
                par[w] = u
                heapq.heappush(h, (nd, w))
    return d, par


def seeds_by_component(V, E, anchor, band=SEED_BAND, weld=0.0):
    """按连通分量落种：分量内离锚点 ≤band 的点全做种子，没有就退化为最近点。

    返回 (seeds, comp)：comp 是每个顶点的分量 id（-1 表示不在任何分量）。
    """
    V = np.asarray(V)
    adj = build_adj(E, V=V, weld=weld)
    comp = np.full(len(V), -1)
    cid = 0
    for g in range(len(V)):
        if comp[g] >= 0:
            continue
        st = [g]
        comp[g] = cid
        while st:
            u = st.pop()
            for w, _l in adj.get(u, ()):
                if comp[w] < 0:
                    comp[w] = cid
                    st.append(w)
        cid += 1
    anchor = np.asarray(anchor)
    dn = np.linalg.norm(V - anchor, axis=1)
    seeds = []
    for c in range(cid):
        verts = np.where(comp == c)[0]
        near = verts[dn[verts] <= band]
        if not len(near):
            near = [verts[int(np.argmin(dn[verts]))]]
        seeds.extend(int(i) for i in near)
    return seeds, comp


def local_maxima(d, adj, prom_min=PROM_MIN, depth_frac=DEPTH_FRAC, reachable=1e8,
                 edge_scale=None):
    """`edge_scale` 给定（通常是中位边长）时，突出度下限抬到 max(prom_min, 1.5×边长)：
    低模三角本来就几毫米大，固定 4mm 会把整片曲面都判成结构点（koharu 15k 顶点实测 3049 个）。"""
    """测地局部极大（结构点）：2 环内不比任何邻点低，且突出度与深度都过阈值。

    突出度 = d[自己] − 2 环内最小 d；一根手指的指尖是整片高深度区域的顶，突出度天然
    大；腕口/肩窝的浅起伏突出度小，被 prom 滤掉；网格整体近端的浅坑被 depth 滤掉。
    """
    d = np.asarray(d)
    if edge_scale:
        prom_min = max(prom_min, 1.5 * float(edge_scale))
    ok = d < reachable
    dmax = float(d[ok].max()) if ok.any() else 0.0
    out = []
    for g in np.where(ok)[0]:
        nb = {x[0] for x in adj.get(int(g), ())}
        if not nb:
            continue
        nb3 = set(nb)
        for j in list(nb):
            nb3 |= {x[0] for x in adj.get(j, ())}
        if d[g] < max([d[x] for x in nb] + [d[g]]) - 1e-9:
            continue
        prom = d[g] - min([d[x] for x in nb3] + [d[g]])
        if prom > prom_min and d[g] > depth_frac * dmax:
            out.append((int(g), float(d[g]), float(prom)))
    return out


def dedupe_points(P, d, merge=0.018):
    """结构点按欧氏半径去重（同 finger_count 口径）：一根指管只留最深的一个。"""
    kept = []
    for i in np.argsort(-np.asarray(d)):
        p = np.asarray(P)[i]
        if not any(np.linalg.norm(p - np.asarray(P)[k]) < merge for k, _ in kept):
            kept.append((int(i), float(d[i])))
    return kept


def ring_mask(adj, seeds, rings=RINGS):
    """结构点向外扩 `rings` 环的布尔掩码：贴着真结构的那一圈。"""
    n = max((max(k, *(x[0] for x in v)) for k, v in adj.items()), default=-1) + 1
    m = np.zeros(n, dtype=bool)
    frontier = set(int(s) for s in seeds)
    m[list(frontier)] = True
    for _ in range(int(rings)):
        nxt = set()
        for u in frontier:
            for w, _l in adj.get(u, ()):
                if not m[w]:
                    nxt.add(w)
        m[list(nxt)] = True
        frontier = nxt
    return m


def classify_edges(E_bad, sal_mask, adj=None, rings=RINGS):
    """把坏边按「是否贴在结构点上」分成 structural / noise（纯函数，可单测）。

    判据：坏边任一端点落在结构点 `rings` 环内 → structural（真凸脊上的形变，
    数字大但属于该修还是该留要看它是不是设计本身）；否则 noise（孤立三角尖刺）。
    """
    mask = np.asarray(sal_mask, dtype=bool) if not isinstance(sal_mask, np.ndarray) else sal_mask
    if adj is not None and len(adj):
        mask = ring_mask(adj, np.where(mask)[0], rings)
    st, nz = [], []
    for a, b in np.asarray(E_bad, dtype=int):
        if (a < len(mask) and mask[a]) or (b < len(mask) and mask[b]):
            st.append([int(a), int(b)])
        else:
            nz.append([int(a), int(b)])
    return {"structural": st, "noise": nz,
            "n_structural": len(st), "n_noise": len(nz),
            "struct_share": float(len(st)) / max(len(st) + len(nz), 1)}
