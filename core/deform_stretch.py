# -*- coding: utf-8 -*-
"""deform_stretch.py — 静息拓扑缓存与边长伸长度量（bind_views / pose_metrics 共用）。"""
import sys


def edge_topo(objs, rest):
    """每件的边索引 + rest 边长（缓存一次，静息拓扑是不变量）。

    evaluated 顶点数与 rest 不一致（有加面修改器）的件跳过——拿错位的索引算边长
    会比不量更糟，宁可少一件。
    """
    import numpy as np
    out, skipped = [], 0
    for o, p0 in zip(objs, rest):
        me = o.data
        ne = len(me.edges)
        p0 = np.asarray(p0, dtype=np.float64)
        if ne == 0 or len(p0) != len(me.vertices):
            out.append(None)
            skipped += 1
            continue
        E = np.empty(ne * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", E)
        E = E.reshape(-1, 2)
        L0 = np.linalg.norm(p0[E[:, 0]] - p0[E[:, 1]], axis=1)
        out.append((E, L0, len(p0)))
    if skipped:
        print("WARN 边度量跳过 %d 件（零边或顶点数不一致）" % skipped, file=sys.stderr)
    return out


def stretch(topo, posed, gate_mm):
    """→ (每件每顶点最大伸长 mm 数组, 峰值 mm, 超线边数)。

    为什么不用位移当读数：单骨旋转 θ 时，任何顶点位移恒为 2·L·sin(θ/2)（L=该点到骨
    的刚性半径），抬臂 90° 必然报 ~379mm——那是**杠杆臂**，不是缺陷。实测 7 个姿态
    与 2L·sin(θ/2) 吻合到 0.6% 以内（2026-12-11）。伸长量只看相邻顶点是否被拆开，
    对刚体运动免疫，与 glb_probe 的 gt_edge 同口径。
    """
    import numpy as np
    per_vert, peak, over = [], 0.0, 0
    for t, p1 in zip(topo, posed):
        if t is None:
            per_vert.append(None)
            continue
        E, L0, n = t
        p1 = np.asarray(p1, dtype=np.float64)
        if len(p1) != n:
            per_vert.append(None)
            continue
        L1 = np.linalg.norm(p1[E[:, 0]] - p1[E[:, 1]], axis=1)
        d = (L1 - L0) * 1000.0
        v = np.zeros(n, dtype=np.float32)
        np.maximum.at(v, E[:, 0], d)
        np.maximum.at(v, E[:, 1], d)
        per_vert.append(v)
        if len(d):
            peak = max(peak, float(d.max()))
        over += int((d >= gate_mm).sum())
    return per_vert, peak, over


# 兼容旧调用名（bind_views 内曾以私有名暴露）
_edge_topo = edge_topo
_stretch = stretch