# -*- coding: utf-8 -*-
"""hand_chain_common.py — 蹼区/指链脚本共享的纯 numpy 算法（不依赖 bpy）。

供 `hand_web_blend.py` 与 `hand_web_cut.py` 共用：边分类、顶点指链归属、
边长比、邻接表、单轮权重平滑与分类型 p95 统计。
"""
import numpy as np


def classify_edge(ca, cb):
    """ca/cb 为两端所属指链前缀（None=无指权重）：same / web / palm / other。"""
    if ca is not None and cb is not None:
        return "same" if ca == cb else "web"
    if ca is not None or cb is not None:
        return "palm"
    return "other"


def chain_of_groups(groups, gname, min_weight=0.05):
    """从顶点权重组列表取最大权重所属指链前缀；不足阈值返回 None。"""
    best, bw = None, 0.0
    for g in groups:
        if g.group in gname and g.weight > bw:
            best, bw = gname[g.group], g.weight
    return best.split(".")[0] if bw > min_weight else None


def mesh_chains(m, gname):
    return [chain_of_groups(v.groups, gname) for v in m.data.vertices]


def edge_neighbors(E):
    nb = {}
    for a, b in E:
        nb.setdefault(int(a), set()).add(int(b))
        nb.setdefault(int(b), set()).add(int(a))
    return nb


def edge_lengths(V, E):
    return np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1)


def edge_ratios(L0, L1, eps=1e-9):
    return np.maximum(L1 / np.maximum(L0, eps), L0 / np.maximum(L1, eps))


def edge_kind_stats(r, E, chains):
    """按 same/web/palm 汇总 n / p95 / max；空类不写入。"""
    out = {}
    ch = {i: chains[i] for i in range(len(chains))}
    for kind in ("same", "web", "palm"):
        t = np.array([r[k] for k, (a, b) in enumerate(E)
                      if classify_edge(ch.get(int(a)), ch.get(int(b))) == kind])
        if len(t):
            out[kind] = {"n": int(len(t)), "p95": round(float(np.percentile(t, 95)), 2),
                         "max": round(float(t.max()), 2)}
    return out


def smooth_weights_once(cur, nb):
    """对区域做一轮 Laplacian 权重平滑，逐点归一；保留旧键并把新键补入。"""
    nxt = {}
    for i, wi in cur.items():
        acc = dict(wi)
        n = 1.0
        for j in nb.get(i, ()):
            for k, wv in cur.get(j, {}).items():
                acc[k] = acc.get(k, 0.0) + wv
            n += 1.0
        s = sum(acc.values())
        if s <= 1e-9:
            continue
        row = {k: 0.0 for k in wi}
        for k, wv in acc.items():
            row[k] = wv / s
        nxt[i] = row
    return nxt