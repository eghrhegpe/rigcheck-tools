# -*- coding: utf-8 -*-
"""weight_util.py — 逐顶点权重的唯一读法（纯函数，不开 Blender）

同一段「主导骨 / 某链权重和」的循环，在 `binding_sanity`、`bone_extent`、
`component_audit`、`hilite_render`、`misbind_audit`、`paint_by_bone`、`geodesic_bind`、
`frame_worst` 里各抄过一份（`dupe_audit` 一跑就是 6–8 处一簇）。差异只有两点：
① 要不要把「组名不在骨架里」的选区组排除（莲的 `SEL_Hair`）；② 事后拿索引还是名字。

所以这里只做两件事，剩下交给调用方：

    names = [g.name for g in ob.vertex_groups]
    dom = dominant(names, ob.data.vertices)                 # int32 组索引，-1=无组
    w   = chain_weight(names, ob.data.vertices, pred)       # float 每顶点权重和

口径（与旧实现逐字一致，别改）：并列取**先出现**的那个（`>` 而非 `>=`）；
权重 0 的组不参与（初始 bw=0.0）；被 allow 过滤掉的组不参与主导权。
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
