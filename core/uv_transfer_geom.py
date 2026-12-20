# -*- coding: utf-8 -*-
"""core/uv_transfer_geom.py — 表面 UV 迁移的纯几何/OBJ 输出基元（L0）。

供 `tools/uv/uv_transfer_surface.py` 复用；只依赖 numpy 与其它 core 模块，
不包含迁移策略、参数归一化或状态类。
"""
from __future__ import annotations

import os
import numpy as np


def index_uv_corners(UVc):
    """角点 UV (nf,3,2) → (VT, FT)：去重 vt，FT 为每角点 vt 索引。"""
    seen, VT, FT = {}, [], []
    for fi in range(len(UVc)):
        row = []
        for ki in range(3):
            key = tuple(np.round(UVc[fi, ki], 6))
            if key not in seen:
                seen[key] = len(VT)
                VT.append(UVc[fi, ki])
            row.append(seen[key])
        FT.append(row)
    return np.array(VT, float), np.array(FT, int)


def write_transfer_obj(path, V, F, UVc):
    """Write the transfer OBJ without inventing coordinates for uncovered corners."""
    if not np.isfinite(UVc).all():
        raise ValueError("cannot export OBJ with unverified UV corners")
    VT, FT = index_uv_corners(UVc)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for p in V:
            fh.write("v %.6f %.6f %.6f\n" % tuple(p))
        for p in VT:
            fh.write("vt %.6f %.6f\n" % (p[0], p[1]))
        for f, row in zip(F, FT):
            fh.write("f %s\n" % " ".join("%d/%d" % (a, b + 1) for a, b in zip(f + 1, row)))


def _barycentric(p, a, b, c):
    """p 在三角 abc 的重心坐标；退化返回 None。"""
    v0, v1, v2 = b - a, c - a, p - a
    d00 = v0 @ v0
    d01 = v0 @ v1
    d11 = v1 @ v1
    den = d00 * d11 - d01 * d01
    if abs(den) < 1e-20:
        return None
    l1 = (d11 * (v2 @ v0) - d01 * (v2 @ v1)) / den
    l2 = (d00 * (v2 @ v1) - d01 * (v2 @ v0)) / den
    w = 1.0 - l1 - l2
    return np.array([w, l1, l2])


def _closest_point_tri(p, a, b, c):
    """点到三角最近点（Ericson），返回 (closest, 距离, 重心)。退化返回 None。"""
    from core.si_geom import closest_on_tris

    # Clamping barycentrics does not give the Euclidean projection onto an edge.
    cp = closest_on_tris(p[None], a[None], b[None], c[None])[0, 0]
    bary = _barycentric(cp, a, b, c)
    if bary is None or not np.isfinite(bary).all():
        return None
    return cp, float(np.linalg.norm(p - cp)), bary


def _coplanar_faces(V, F, i, j, diag, tol=1e-7):
    """两个三角是否共面同向（法线平行且平面偏移可忽略）。"""
    p = V[F[i]]; q = V[F[j]]
    n1 = np.cross(p[1] - p[0], p[2] - p[0]); n2 = np.cross(q[1] - q[0], q[2] - q[0])
    l1 = float(np.linalg.norm(n1)); l2 = float(np.linalg.norm(n2))
    if l1 <= 1e-18 or l2 <= 1e-18:
        return False
    n1 = n1 / l1; n2 = n2 / l2
    if float(np.dot(n1, n2)) < 1.0 - 1e-9:
        return False
    return abs(float(np.dot(n1, q[0] - p[0]))) <= tol * max(float(diag), 1.0)


def _surface_islands(Fw):
    """焊接后高模面按共享边分 3D 连通块（同一件衣服的相邻 chart 同岛；分离的三角/配件不同岛）。"""
    from core import topo as _topo
    edge = {}
    for fi, f in enumerate(Fw):
        for k in range(3):
            a, b = int(f[k]), int(f[(k + 1) % 3])
            edge.setdefault((min(a, b), max(a, b)), []).append(fi)
    pairs = [(hs[0], hs[1]) for hs in edge.values() if len(hs) == 2]
    labels, _ = _topo.face_components(len(Fw), pairs)
    return np.asarray(labels)


def _tri_normals(V, F):
    """逐三角单位法线；退化面返回零向量。"""
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(ln > 1e-18, n / np.maximum(ln, 1e-18), 0.0)
