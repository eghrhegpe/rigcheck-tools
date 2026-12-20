# -*- coding: utf-8 -*-
"""core/uv_geom.py — UV 几何原语的唯一实现（L0；纯 numpy，无 CLI、无 bpy）。

这里只放跨模块复用的纯函数；调用方以薄 adapter 或直接引用本模块，不复制公式。
- tri_area2 / signed_area2 / abs_area2 / polygon_signed_area：2D 面积公式单源；
- face_areas3：3D 三角面积向量化；
- weld_faces_by_position：按量化位置焊接重复顶点（UV 迁移/复用测量共用）；
- uv_chart_labels：共享边两端 UV 连续 → chart 连通分量（uv_transfer_surface /
  uv_reuse_metrics 共用，口径同 core.topo.face_components）。
"""
from __future__ import annotations

import numpy as np


def tri_area2(ax, ay, bx, by, cx, cy):
    """2D 三角形有符号双倍面积 (b-a)×(c-a)。"""
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def signed_area2(uv):
    """逐三角有符号 UV 面积：(..., 3, 2) → (...)，0.5×叉积。"""
    du = uv[..., 1, :] - uv[..., 0, :]
    dv = uv[..., 2, :] - uv[..., 0, :]
    return 0.5 * (du[..., 0] * dv[..., 1] - du[..., 1] * dv[..., 0])


def abs_area2(uv):
    """逐三角 UV 面积绝对值：(..., 3, 2) → (...)。"""
    return np.abs(signed_area2(uv))


def polygon_signed_area(pts):
    """多边形有符号面积（鞋带公式）；pts 形状 (n, 2)。"""
    pts = np.asarray(pts, float)
    x = pts[:, 0]
    y = pts[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def face_areas3(P, F):
    """三角面 3D 面积：(P (N,3), F (M,3)) → (M,)；也接受空面列表。"""
    if len(F) == 0 and np.ndim(F) == 1:
        return np.empty(0, dtype=float)
    a = P[F[:, 1]] - P[F[:, 0]]
    b = P[F[:, 2]] - P[F[:, 0]]
    return 0.5 * np.linalg.norm(np.cross(a, b), axis=1)


def weld_faces_by_position(V, F, decimals=6):
    """按 3D 位置焊接重复顶点；面序保持 1:1，返回 (Vw, Fw)。"""
    keys = np.round(V, decimals)
    lookup = {}
    Vw, Fw = [], []
    for f in F:
        row = []
        for vi in f:
            k = tuple(keys[int(vi)])
            if k not in lookup:
                lookup[k] = len(Vw)
                Vw.append(V[int(vi)])
            row.append(lookup[k])
        Fw.append(row)
    return np.asarray(Vw, float), np.asarray(Fw, int)


def uv_chart_labels(F, UV, atol=1e-6):
    """共享边且两端角点 UV 连续 → 同 chart 的连通分量编号（0-based face labels）。

    UV 形状与 F 对齐：(nf, 3, 2)（或可索引为每面 3 个顶点位置的角点 UV）。
    """
    n = len(F)
    pairs = []
    edge = {}
    for fi, f in enumerate(F):
        for k in range(3):
            a, b = int(f[k]), int(f[(k + 1) % 3])
            key = (min(a, b), max(a, b))
            edge.setdefault(key, []).append((fi, k))

    def corner_uv(fi, vert):
        for ki in range(3):
            if F[fi, ki] == vert:
                return UV[fi, ki]
        return None

    for holders in edge.values():
        if len(holders) != 2:
            continue
        (i, ki), (j, kj) = holders
        a, b = int(F[i, ki]), int(F[i, (ki + 1) % 3])
        ui_a, ui_b = corner_uv(i, a), corner_uv(i, b)
        uj_a, uj_b = corner_uv(j, a), corner_uv(j, b)
        same = (ui_a is not None and uj_a is not None and uj_b is not None
                and np.allclose(ui_a, uj_a, atol=atol)
                and np.allclose(ui_b, uj_b, atol=atol))
        if same:
            pairs.append((i, j))
    from core import topo as _topo
    labels, _ = _topo.face_components(n, pairs)
    return labels.astype(int)