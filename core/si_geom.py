# -*- coding: utf-8 -*-
"""si_geom.py — 自交/真深度族共用的几何原语单一实现（纯 numpy，不碰 bpy）。

2026-12-16 收口：clearance 真深度探针在 `.work/` 里留下了 11 个一次性脚本，
其中 6 份各自写 OBJ 装载、3 种「三角→件号」归属写法、2 份绕数公式、2 份射线求交。
本模块把其中真正通用的部分收成一处：

  · `load_obj_tris`       —— OBJ → (V, faces, tris, tri2poly)，三角化顺序与
                             `self_intersect._tri_fan` 完全一致（同序才可用 face 号对账）。
  · `tri_part_ids`        —— 三角 → 连通件号（多数票；平票取先出现的顶点件号）。
  · `closest_on_tris`     —— 点到三角形最近点（Ericson 区域法，向量化；全仓唯一实现）。
  · `closest_dists`       —— 点到壳面最近距离/最近点（对 T 全部三角取最小）。
  · `winding_numbers`     —— 广义绕数（Van Oosterom–Strackee 立体角和 / 4π）。
                             与 `bone/bone_solid.solid_angle` 同一公式（测试互校）。
  · `ray_parity_inside`   —— 固定方向射线奇偶判内外（仅作对照，不用于主口径）。
  · `sphere_dirs`         —— 球面均布方向（Fibonacci 半球法）。

单位随输入（OBJ 的模型单位，本仓白模是米）；mm 换算由调用方乘 1000。
"""
from __future__ import annotations

import numpy as np

from core import objfile

RAY_D = np.array([0.373, 0.529, 0.761], dtype=np.float64)
RAY_D = RAY_D / np.linalg.norm(RAY_D)


def load_obj_tris(path):
    """OBJ → (V (N,3) float64, faces 0-based list[list[int]], tris (M,3) int64, tri2poly (M,) int64)。

    三角化与 `self_intersect._tri_fan` 同序：面 f 贡献 (f0,f1,f2),(f0,f2,f3),…。
    """
    V, _VT, F = objfile.parse_obj(str(path))
    faces = [[int(i) for i in vs] for vs, _ in F]
    tris, t2p = [], []
    for pi, f in enumerate(faces):
        if len(f) < 3:
            continue
        for k in range(1, len(f) - 1):
            tris.append((f[0], f[k], f[k + 1]))
            t2p.append(pi)
    return (np.asarray(V, dtype=np.float64),
            faces,
            np.asarray(tris, dtype=np.int64).reshape(-1, 3),
            np.asarray(t2p, dtype=np.int64))


def tri_part_ids(tris, vertex_comp, n_verts=None):
    """每个三角的连通件号（行内 3 个顶点的多数票；平票取先出现者）。

    越界/空件号记为 -1。与旧探针的 `Counter(..).most_common(1)` 逐三角等价。
    """
    vc = np.asarray(vertex_comp, dtype=np.int64)
    nv = len(vc) if n_verts is None else int(n_verts)
    tr = np.asarray(tris, dtype=np.int64)
    ids = np.full(len(tr), -1, dtype=np.int64)
    if len(tr) == 0:
        return ids
    safe = np.where((tr >= 0) & (tr < nv), tr, 0)
    comp = vc[safe]
    valid = (tr >= 0) & (tr < nv) & (comp >= 0)
    out = np.full(len(tr), -1, dtype=np.int64)
    for i in range(len(tr)):
        cs = [int(comp[i, k]) for k in range(3) if valid[i, k]]
        if not cs:
            continue
        # 多数票；平票取先出现（与 Counter.most_common 的稳定顺序一致）
        best, best_n = cs[0], 0
        for c in cs:
            n = cs.count(c)
            if n > best_n:
                best, best_n = c, n
        out[i] = best
    return out


def closest_on_tris(p, A, B, C):
    """p:(c,3) 三角 A/B/C:(m,3) → (c,m,3) 最近点。Ericson 区域法，numpy 向量化。"""
    p = np.asarray(p, dtype=np.float64)[:, None, :]
    A = np.asarray(A, dtype=np.float64)
    B = np.asarray(B, dtype=np.float64)
    C = np.asarray(C, dtype=np.float64)
    ab = (B - A)[None]
    ac = (C - A)[None]
    ap = p - A[None]
    d1 = (ab * ap).sum(-1)
    d2 = (ac * ap).sum(-1)
    bp = p - B[None]
    d3 = (ab * bp).sum(-1)
    d4 = (ac * bp).sum(-1)
    cp = p - C[None]
    d5 = (ab * cp).sum(-1)
    d6 = (ac * cp).sum(-1)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    den = va + vb + vc
    with np.errstate(divide="ignore", invalid="ignore"):
        vv = np.where(den != 0, vb / np.where(den != 0, den, 1.0), 0.0)
        ww = np.where(den != 0, vc / np.where(den != 0, den, 1.0), 0.0)
    u = 1.0 - vv - ww
    v = vv.copy()
    w = ww.copy()

    def _set(mask, uu, vv_, ww_):
        u[mask] = uu[mask] if hasattr(uu, "shape") else uu
        v[mask] = vv_[mask] if hasattr(vv_, "shape") else vv_
        w[mask] = ww_[mask] if hasattr(ww_, "shape") else ww_

    m = (d1 <= 0) & (d2 <= 0)
    _set(m, 1.0, 0.0, 0.0)
    m = (d3 >= 0) & (d4 <= d3)
    _set(m, 0.0, 1.0, 0.0)
    m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = d1 / np.where((d1 - d3) != 0, d1 - d3, 1.0)
    _set(m, 1.0 - t, t, 0.0)
    m = (d6 >= 0) & (d5 <= d6)
    _set(m, 0.0, 0.0, 1.0)
    m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = d2 / np.where((d2 - d6) != 0, d2 - d6, 1.0)
    _set(m, 1.0 - t, 0.0, t)
    m = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        den2 = (d4 - d3) + (d5 - d6)
        t = (d4 - d3) / np.where(den2 != 0, den2, 1.0)
    _set(m, 0.0, 1.0 - t, t)
    return (u[..., None] * A[None] + v[..., None] * B[None] + w[..., None] * C[None])


def closest_dists(points, V, T, chunk=12):
    """points:(n,3) → (dist 米 (n,), 最近三角下标 (n,), 最近点 (n,3), 最近三角法线 (n,3))。"""
    points = np.asarray(points, dtype=np.float64)
    A = V[T[:, 0]]
    B = V[T[:, 1]]
    C = V[T[:, 2]]
    out_d = np.empty(len(points))
    out_j = np.empty(len(points), dtype=np.int64)
    out_q = np.empty((len(points), 3))
    for s in range(0, len(points), chunk):
        pc = points[s:s + chunk]
        cp = closest_on_tris(pc, A, B, C)
        d2 = ((pc[:, None, :] - cp) ** 2).sum(-1)
        j = np.argmin(d2, axis=1)
        out_d[s:s + chunk] = np.sqrt(d2[np.arange(len(pc)), j])
        out_j[s:s + chunk] = j
        out_q[s:s + chunk] = cp[np.arange(len(pc)), j]
    n = np.cross(B - A, C - A)
    nl = np.linalg.norm(n, axis=1)
    n = n / np.maximum(nl, 1e-30)[:, None]
    return out_d, out_j, out_q, n[out_j]


def winding_numbers(points, V, T):
    """广义绕数 w（n,）：闭合壳上 =1（内）/0（外）；非水密壳是平滑近似。

    公式 = Σ_f 2·atan2(num, den) / 4π，与 `bone/bone_solid.py::solid_angle` 同式。
    """
    points = np.asarray(points, dtype=np.float64)
    A = V[T[:, 0]]
    B = V[T[:, 1]]
    C = V[T[:, 2]]
    out = np.empty(len(points))
    for i, p in enumerate(points):
        a = A - p
        b = B - p
        c = C - p
        la = np.linalg.norm(a, axis=1)
        lb = np.linalg.norm(b, axis=1)
        lc = np.linalg.norm(c, axis=1)
        num = (a * np.cross(b, c)).sum(1)
        den = la * lb * lc + (a * b).sum(1) * lc + (b * c).sum(1) * la + (c * a).sum(1) * lb
        out[i] = 2.0 * np.arctan2(num, den).sum() / (4.0 * np.pi)
    return out


def ray_parity_inside(points, V, T, direction=None, eps=1e-9):
    """从每个点沿固定方向打射线，奇数次命中 = 在内（仅作对照口径）。"""
    d = RAY_D if direction is None else np.asarray(direction, dtype=np.float64)
    d = d / np.linalg.norm(d)
    v0 = V[T[:, 0]]
    e1 = V[T[:, 1]] - v0
    e2 = V[T[:, 2]] - v0
    h = np.cross(np.broadcast_to(d, e2.shape), e2)
    a = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(a) > 1e-14
    f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
    res = np.zeros(len(points), dtype=bool)
    for i, p in enumerate(points):
        s = p - v0
        u = f * np.einsum("ij,ij->i", s, h)
        q = np.cross(s, e1)
        v = f * (q @ d)
        t = f * np.einsum("ij,ij->i", e2, q)
        hit = ok & (t > eps) & (u >= -1e-9) & (u <= 1 + 1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)
        res[i] = (int(hit.sum()) % 2) == 1
    return res


def sphere_dirs(n):
    """球面均布的 n 个方向（Fibonacci 半球法，确定性）。"""
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    theta = np.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(theta) * np.sin(phi),
                     np.sin(theta) * np.sin(phi),
                     np.cos(phi)], axis=1)