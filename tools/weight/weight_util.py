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

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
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


def mesh_dom_scan(ob):
    """返回 (me, n, co, ed, names, dom)：rest 坐标、边索引与主导骨。

    2026-12-20 从 core.mesh_scan 移入：函数体调 dominant/group_names（本模块）+ rest_coords，
    只有权重域工具用（weight_geodesic_bind / tools/part/component_audit）；留在 core 会让
    地基反向依赖领域（被依赖方向契约冻结的越界边）。
    """
    import numpy as np
    from riglib import rest_coords
    me = ob.data
    n = len(me.vertices)
    co = rest_coords(ob)
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    names = group_names(ob)
    dom = dominant(names, me.vertices)
    return me, n, co, ed, names, dom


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
