# -*- coding: utf-8 -*-
"""weight_util.py — 逐顶点权重的唯一读法（L0 纯函数，不开 Blender）。

2026-12-20 从 tools/weight/weight_util.py 拆出纯读法到 core；依赖 riglib.rest_coords 的
`mesh_dom_scan` 留在 tools/weight/weight_util.py 兼容层，避免 core 反向依赖工具环境。
"""
from __future__ import annotations

import numpy as np


def dominant(names, verts, allow=None):
    """每顶点主导组索引（int32）；`allow` 给定时只在这些组名里挑。"""
    n = len(verts)
    dom = np.full(n, -1, dtype=np.int32)
    ok = None if allow is None else set(allow)
    for v in verts:
        best, bw = -1, 0.0
        for g in v.groups:
            if g.weight > bw and (ok is None or names[g.group] in ok):
                best, bw = g.group, g.weight
        dom[v.index] = best
    return dom


def chain_weight(names, verts, pred):
    """每顶点在「满足 pred(组名)」的组上的权重和。"""
    w = np.zeros(len(verts), dtype=np.float64)
    for v in verts:
        s = 0.0
        for g in v.groups:
            if pred(names[g.group]):
                s += g.weight
        w[v.index] = s
    return w


def group_names(ob):
    return [g.name for g in ob.vertex_groups]


def dominant_share(names, verts, allow=None):
    """(每顶点主导组下标, 每组的「主导顶点数」)。计数口径：**顶点数**，不是权重和。"""
    dom = dominant(names, verts, allow)
    n = len(names)
    cnt = np.bincount(dom[dom >= 0], minlength=n).astype(np.int64) if n else np.zeros(0, np.int64)
    return dom, cnt


def dominant_name(names, verts, allow=None, by="count"):
    """件级主导骨名（空则 "-"）。

    `by="count"`：被多少顶点当成主导（`part_sweep` 的 p95/R 就是按件讲，口径必须是件）；
    `by="sum"`：权重和最大（`clip_part_probe` 旧口径，会把覆盖面宽的骨算大，
    和"件的主导骨"不是同一件事，保留但必须显式传）。
    """
    names = list(names)
    if not names:
        return "-"
    if by == "sum":
        tot = np.zeros(len(names), dtype=np.float64)
        for v in verts:
            for g in v.groups:
                if g.weight > 0.0:
                    tot[g.group] += g.weight
        return names[int(tot.argmax())] if tot.any() else "-"
    _, cnt = dominant_share(names, verts, allow)
    return names[int(cnt.argmax())] if cnt.any() else "-"


def dominant_names(names, verts, allow=None):
    """每顶点主导**组名**（object 数组，无权重的记空串）。"""
    dom = dominant(names, verts, allow)
    out = np.empty(len(verts), dtype=object)
    for i, d in enumerate(dom):
        out[i] = names[int(d)] if d >= 0 else ""
    return out
