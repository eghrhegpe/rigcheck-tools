# -*- coding: utf-8 -*-
"""si_geom.py — 自交/真深度族共用的几何原语单一实现（纯 numpy，不碰 bpy）。

2026-12-16 收口：clearance 真深度探针在 `.work/` 里留下了 11 个一次性脚本，
其中 6 份各自写 OBJ 装载、3 种「三角→件号」归属写法、2 份绕数公式、2 份射线求交。
本模块把其中真正通用的部分收成一处：

  · `load_obj_tris`       —— OBJ → (V, faces, tris, tri2poly)，三角化顺序与
                             `self_intersect._tri_fan` 完全一致（同序才可用 face 号对账）。
  · `tri_part_ids`        —— 三角 → 连通件号（多数票；平票取先出现的顶点件号）。
  · `closest_on_tris`     —— 点到三角形最近点（Ericson 区域法，向量化；全仓唯一实现）。
  · `closest_dists`       —— 点到壳面最近距离/最近点/最近三角法线；三角 AABB 下界剪枝，
                             只对可能最近的三角做 Ericson，与暴力全三角逐位一致
                             （`_closest_dists_brute` 留作对照基准）。
  · `winding_numbers`     —— 广义绕数（Van Oosterom–Strackee 立体角和 / 4π），按「点×三角」
                             预算分批向量化；与 `bone/bone_solid.solid_angle` 同式（测试互校）。
  · `ray_parity_inside`   —— 固定方向射线奇偶判内外（仅作对照，不用于主口径），分批向量化。
  · `ray_prep` / `build_bvh` / `rays_first_hit` / `ray_first_hit`
                          —— 射线求交：三角形 AABB 层次树（质心中位数二分，纯 Python 标量遍历）
                             取最近命中；`ray_prep` 无 bvh 键时退回全三角 AABB slab 粗筛，
                             两条路径与 Möller–Trumbore 暴力结果一致。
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


def mesh_health(V, T):
    """网格数值健康检查（几何可信边界）：非有限坐标、零面积退化三角。

    退化判定用尺度相关容差：0.5*|cross| <= 1e-12 * diag^2 记退化（diag=包围盒对角线）。
    只报事实，不改几何；调用方决定是否拒算或降级。
    """
    V = np.asarray(V, dtype=np.float64)
    T = np.asarray(T, dtype=np.int64)
    finite_v = np.isfinite(V).all(axis=1)
    nonfinite_v = int((~finite_v).sum())
    nonfinite_t = 0
    degenerate = 0
    diag = 1.0
    if len(V):
        ext = V[finite_v].max(axis=0) - V[finite_v].min(axis=0) if finite_v.any() else np.zeros(3)
        diag = float(np.linalg.norm(ext)) or 1.0
    if len(T):
        tri_ok = finite_v[T].all(axis=1)
        nonfinite_t = int((~tri_ok).sum())
        if tri_ok.any():
            A, B, C = V[T[tri_ok, 0]], V[T[tri_ok, 1]], V[T[tri_ok, 2]]
            area2 = np.linalg.norm(np.cross(B - A, C - A), axis=1)  # 2*面积
            degenerate = int((0.5 * area2 <= 1e-12 * diag * diag).sum())
    return dict(n_verts=int(len(V)), n_tris=int(len(T)),
                nonfinite_vertices=nonfinite_v, nonfinite_tris=nonfinite_t,
                degenerate_tris=degenerate, diag=diag,
                note="degenerate=0.5*|cross| <= 1e-12*diag^2；数值不确定只报事实，不默认成 0")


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


def _closest_dists_brute(points, V, T, chunk=None):
    """暴力全三角最近点（对照/基准用）。"""
    points = np.asarray(points, dtype=np.float64)
    if chunk is None:
        chunk = batch_chunk(len(T), budget=300000, cap=32)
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


def closest_dists(points, V, T, chunk=None):
    """points:(n,3) → (dist 米 (n,), 最近三角下标 (n,), 最近点 (n,3), 最近三角法线 (n,3))。

    精确加速：先用每个三角的 AABB 算距离下界（点×三角一次向量化），每点只对
    「下界 ≤ 当前最优距离」的三角做 Ericson 最近点。下界数学上不超过真距离，故不会
    漏掉真最近三角；平票时按三角下标升序取先出现者，与全量 argmin 结果逐位一致。
    """
    points = np.asarray(points, dtype=np.float64)
    n = len(points)
    A = V[T[:, 0]]
    B = V[T[:, 1]]
    C = V[T[:, 2]]
    m = len(T)
    nrm = np.cross(B - A, C - A)
    nl = np.linalg.norm(nrm, axis=1)
    nrm = nrm / np.maximum(nl, 1e-30)[:, None]
    out_d = np.empty(n)
    out_j = np.empty(n, dtype=np.int64)
    out_q = np.empty((n, 3))
    if n == 0 or m == 0:
        if n == 0:
            return out_d, out_j, out_q, np.empty((0, 3))
        raise ValueError("closest_dists: 目标壳没有三角")
    if chunk is None:
        chunk = batch_chunk(m, budget=300000, cap=32)
    amin = np.minimum(np.minimum(A, B), C)
    amax = np.maximum(np.maximum(A, B), C)
    K0 = int(min(24, m))

    def _eval(p, idx):
        cp = closest_on_tris(p[None, :], A[idx], B[idx], C[idx])[0]
        return ((cp - p) ** 2).sum(1), cp

    for s0 in range(0, n, chunk):
        pc = points[s0:s0 + chunk]
        c = len(pc)
        dx = np.maximum(np.maximum(amin[None, :, 0] - pc[:, None, 0],
                                   pc[:, None, 0] - amax[None, :, 0]), 0.0)
        dy = np.maximum(np.maximum(amin[None, :, 1] - pc[:, None, 1],
                                   pc[:, None, 1] - amax[None, :, 1]), 0.0)
        dz = np.maximum(np.maximum(amin[None, :, 2] - pc[:, None, 2],
                                   pc[:, None, 2] - amax[None, :, 2]), 0.0)
        lb2 = dx * dx + dy * dy + dz * dz
        for r in range(c):
            p = pc[r]
            row = lb2[r]
            # 先取 AABB 下界最小的 K0 个三角，得到一个真实距离上界
            if K0 < m:
                idx0 = np.argpartition(row, K0 - 1)[:K0]
            else:
                idx0 = np.arange(m)
            d2_0, cp0 = _eval(p, idx0)
            k = int(np.argmin(d2_0))
            best_d2 = float(d2_0[k])
            # 下界 ≤ 当前上界的全部三角（含平票）都要复核；升序保证平票取低下标
            cand = np.where(row <= best_d2 * (1.0 + 1e-12) + 1e-30)[0]
            if len(cand) == 0:
                cand = idx0
            d2_c, cp_c = _eval(p, cand)
            kk = int(np.argmin(d2_c))
            best_d2 = float(d2_c[kk])
            out_d[s0 + r] = np.sqrt(best_d2)
            out_j[s0 + r] = int(cand[kk])
            out_q[s0 + r] = cp_c[kk]
    return out_d, out_j, out_q, nrm[out_j]


def batch_chunk(n_tris, budget=300000, cap=32):
    """按「点×三角」元素预算自适应批大小：批量向量化但不让中间数组爆内存。"""
    return int(max(1, min(int(cap), int(budget) // max(1, int(n_tris)))))


def winding_numbers(points, V, T, chunk=None):
    """广义绕数 w（n,）：闭合壳上 =1（内）/0（外）；非水密壳是平滑近似。

    公式 = Σ_f 2·atan2(num, den) / 4π，与 `bone/bone_solid.py::solid_angle` 同式。
    按 chunk 个点一批向量化（默认按点数×三角数预算自适应）；每点的求和顺序不变。
    """
    points = np.asarray(points, dtype=np.float64)
    n = len(points)
    if n == 0:
        return np.empty(0)
    A = V[T[:, 0]]
    B = V[T[:, 1]]
    C = V[T[:, 2]]
    if chunk is None:
        chunk = batch_chunk(len(T), budget=200000, cap=16)
    out = np.empty(n)
    for s in range(0, n, chunk):
        p = points[s:s + chunk]
        a = A[None] - p[:, None]
        b = B[None] - p[:, None]
        c = C[None] - p[:, None]
        la = np.linalg.norm(a, axis=2)
        lb = np.linalg.norm(b, axis=2)
        lc = np.linalg.norm(c, axis=2)
        num = (a * np.cross(b, c)).sum(2)
        den = (la * lb * lc + (a * b).sum(2) * lc + (b * c).sum(2) * la
               + (c * a).sum(2) * lb)
        out[s:s + chunk] = 2.0 * np.arctan2(num, den).sum(1) / (4.0 * np.pi)
    return out


def ray_parity_inside(points, V, T, direction=None, eps=1e-9, chunk=None):
    """从每个点沿固定方向打射线，奇数次命中 = 在内（仅作对照口径）。按点分批向量化。"""
    d = RAY_D if direction is None else np.asarray(direction, dtype=np.float64)
    d = d / np.linalg.norm(d)
    points = np.asarray(points, dtype=np.float64)
    n = len(points)
    if n == 0:
        return np.zeros(0, dtype=bool)
    v0 = V[T[:, 0]]
    e1 = V[T[:, 1]] - v0
    e2 = V[T[:, 2]] - v0
    h = np.cross(np.broadcast_to(d, e2.shape), e2)
    a = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(a) > 1e-14
    f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
    if chunk is None:
        chunk = batch_chunk(len(T), budget=200000, cap=16)
    res = np.zeros(n, dtype=bool)
    for s0 in range(0, n, chunk):
        p = points[s0:s0 + chunk]
        s = p[:, None, :] - v0[None]
        u = f[None] * np.einsum("cmj,mj->cm", s, h)
        q = np.cross(s, e1[None])
        v = f[None] * (q @ d)
        t = f[None] * np.einsum("cmj,mj->cm", q, e2)
        hit = (ok[None] & (t > eps) & (u >= -1e-9) & (u <= 1 + 1e-9)
               & (v >= -1e-9) & (u + v <= 1 + 1e-9))
        res[s0:s0 + chunk] = (hit.sum(1) % 2) == 1
    return res


def ray_prep(V, T):
    """射线求交的预计算表（同一网格多次打射线时只建一次）。"""
    v0 = V[T[:, 0]]
    e1 = V[T[:, 1]] - v0
    e2 = V[T[:, 2]] - v0
    amin = np.minimum(np.minimum(V[T[:, 0]], V[T[:, 1]]), V[T[:, 2]])
    amax = np.maximum(np.maximum(V[T[:, 0]], V[T[:, 1]]), V[T[:, 2]])
    bvh = build_bvh(V, T)
    return dict(v0=v0, e1=e1, e2=e2, amin=amin, amax=amax, n_tris=len(T), bvh=bvh)


def build_bvh(V, T, leaf_size=8):
    """三角形 AABB 层次树（把三角按质心中位数二分）。返回纯 Python 列表结构，供逐射线遍历。"""
    V = np.asarray(V, dtype=np.float64)
    T = np.asarray(T, dtype=np.int64)
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    pmin = np.minimum(np.minimum(A, B), C)
    pmax = np.maximum(np.maximum(A, B), C)
    cen = (A + B + C) / 3.0
    order = np.arange(len(T), dtype=np.int64)
    nb = []
    # 节点数组（Python float 列表：逐射线遍历时标量运算比 numpy 标量快）
    bminx, bminy, bminz, bmaxx, bmaxy, bmaxz = [], [], [], [], [], []
    left, right, tris = [], [], []

    def _build(idx):
        node = len(left)
        lo = pmin[idx].min(axis=0)
        hi = pmax[idx].max(axis=0)
        bminx.append(float(lo[0])); bminy.append(float(lo[1])); bminz.append(float(lo[2]))
        bmaxx.append(float(hi[0])); bmaxy.append(float(hi[1])); bmaxz.append(float(hi[2]))
        left.append(-1); right.append(-1); tris.append(None)
        if len(idx) <= leaf_size:
            tris[node] = [int(x) for x in idx]
            return node
        c = cen[idx]
        axis = int(np.argmax(c.max(axis=0) - c.min(axis=0)))
        mid = len(idx) // 2
        part = np.argpartition(c[:, axis], mid)
        lc = _build(idx[part[:mid]])
        rc = _build(idx[part[mid:]])
        left[node] = lc
        right[node] = rc
        return node

    root = _build(order)
    v0 = V[T[:, 0]] - 0.0
    e1 = V[T[:, 1]] - V[T[:, 0]]
    e2 = V[T[:, 2]] - V[T[:, 0]]
    return dict(
        root=root, nb=len(left),
        bminx=np.asarray(bminx), bminy=np.asarray(bminy), bminz=np.asarray(bminz),
        bmaxx=np.asarray(bmaxx), bmaxy=np.asarray(bmaxy), bmaxz=np.asarray(bmaxz),
        left=left, right=right, tris=tris,
        v0x=v0[:, 0].tolist(), v0y=v0[:, 1].tolist(), v0z=v0[:, 2].tolist(),
        e1x=e1[:, 0].tolist(), e1y=e1[:, 1].tolist(), e1z=e1[:, 2].tolist(),
        e2x=e2[:, 0].tolist(), e2y=e2[:, 1].tolist(), e2z=e2[:, 2].tolist(),
        n_tris=int(len(T)))


def _bvh_first_hit(bvh, ox, oy, oz, dx, dy, dz, eps=1e-9, t_max=float("inf")):
    """BVH 逐射线遍历，返回 (三角下标, t)；纯 Python 标量运算。"""
    INF = float("inf")
    ix = 1.0 / dx if abs(dx) > 1e-15 else INF
    iy = 1.0 / dy if abs(dy) > 1e-15 else INF
    iz = 1.0 / dz if abs(dz) > 1e-15 else INF
    bminx, bminy, bminz = bvh["bminx"], bvh["bminy"], bvh["bminz"]
    bmaxx, bmaxy, bmaxz = bvh["bmaxx"], bvh["bmaxy"], bvh["bmaxz"]
    left, right, trisl = bvh["left"], bvh["right"], bvh["tris"]
    v0x, v0y, v0z = bvh["v0x"], bvh["v0y"], bvh["v0z"]
    e1x, e1y, e1z = bvh["e1x"], bvh["e1y"], bvh["e1z"]
    e2x, e2y, e2z = bvh["e2x"], bvh["e2y"], bvh["e2z"]

    def slab(node):
        tx1 = (bminx[node] - ox) * ix
        tx2 = (bmaxx[node] - ox) * ix
        if ix >= 0:
            tmin, tmax = tx1, tx2
        else:
            tmin, tmax = tx2, tx1
        ty1 = (bminy[node] - oy) * iy
        ty2 = (bmaxy[node] - oy) * iy
        if iy >= 0:
            ty_lo, ty_hi = ty1, ty2
        else:
            ty_lo, ty_hi = ty2, ty1
        if ty_lo > tmin:
            tmin = ty_lo
        if ty_hi < tmax:
            tmax = ty_hi
        tz1 = (bminz[node] - oz) * iz
        tz2 = (bmaxz[node] - oz) * iz
        if iz >= 0:
            tz_lo, tz_hi = tz1, tz2
        else:
            tz_lo, tz_hi = tz2, tz1
        if tz_lo > tmin:
            tmin = tz_lo
        if tz_hi < tmax:
            tmax = tz_hi
        return tmin, tmax

    best_t = t_max
    best_i = -1
    stack = [(bvh["root"], 0.0)]
    while stack:
        node, tnear = stack.pop()
        if tnear >= best_t:
            continue
        tn, tf = slab(node)
        if not (tf >= tn) or tf <= eps:
            continue
        if tn >= best_t:
            continue
        if tn < eps:
            tn = eps
        lc = left[node]
        if lc < 0:
            for i in trisl[node]:
                # Möller–Trumbore（标量）
                hx = dy * e2z[i] - dz * e2y[i]
                hy = dz * e2x[i] - dx * e2z[i]
                hz = dx * e2y[i] - dy * e2x[i]
                det = e1x[i] * hx + e1y[i] * hy + e1z[i] * hz
                if -1e-14 < det < 1e-14:
                    continue
                f = 1.0 / det
                sx = ox - v0x[i]
                sy = oy - v0y[i]
                sz = oz - v0z[i]
                u = f * (sx * hx + sy * hy + sz * hz)
                if u < -1e-9 or u > 1.0 + 1e-9:
                    continue
                qx = sy * e1z[i] - sz * e1y[i]
                qy = sz * e1x[i] - sx * e1z[i]
                qz = sx * e1y[i] - sy * e1x[i]
                v = f * (qx * dx + qy * dy + qz * dz)
                if v < -1e-9 or u + v > 1.0 + 1e-9:
                    continue
                t = f * (e2x[i] * qx + e2y[i] * qy + e2z[i] * qz)
                if t > eps and t < best_t:
                    best_t = t
                    best_i = int(i)
            continue
        rc = right[node]
        tl, tfl = slab(lc)
        tr, tfr = slab(rc)
        okl = (tfl >= tl) and (tfl > eps) and (tl < best_t)
        okr = (tfr >= tr) and (tfr > eps) and (tr < best_t)
        if okl and okr:
            if tl <= tr:
                stack.append((rc, tr))
                stack.append((lc, tl))
            else:
                stack.append((lc, tl))
                stack.append((rc, tr))
        elif okl:
            stack.append((lc, tl))
        elif okr:
            stack.append((rc, tr))
    return best_i, best_t


def rays_first_hit(prep, origins, directions, eps=1e-9, chunk=16):
    """多条射线批量求最近命中：origins/directions (R,3) → (idx (R,) int, t (R,) float)。

    有 BVH（`prep["bvh"]`，首次调用时惰性构建并按三角数缓存）时逐射线在 BVH 上
    遍历；否则退回「全三角 AABB slab 粗筛 + 候选 Möller–Trumbore」的暴力路径。
    """
    O = np.asarray(origins, dtype=np.float64).reshape(-1, 3)
    D = np.asarray(directions, dtype=np.float64).reshape(-1, 3)
    D = D / np.maximum(np.linalg.norm(D, axis=1, keepdims=True), 1e-30)
    n = len(O)
    out_idx = np.full(n, -1, dtype=np.int64)
    out_t = np.full(n, np.inf)
    if n == 0:
        return out_idx, out_t
    bvh = prep.get("bvh")
    if bvh is not None:
        oxl, oyl, ozl = O[:, 0].tolist(), O[:, 1].tolist(), O[:, 2].tolist()
        dxl, dyl, dzl = D[:, 0].tolist(), D[:, 1].tolist(), D[:, 2].tolist()
        for r in range(n):
            i, t = _bvh_first_hit(bvh, oxl[r], oyl[r], ozl[r], dxl[r], dyl[r], dzl[r], eps=eps)
            out_idx[r] = i
            out_t[r] = t
        return out_idx, out_t
    # ── 无 BVH：暴力 AABB 粗筛路径（保留作对照/小网格）─────────────────────
    amin, amax = prep["amin"], prep["amax"]
    v0p, e1p, e2p = prep["v0"], prep["e1"], prep["e2"]
    for s0 in range(0, n, chunk):
        o = O[s0:s0 + chunk]
        d = D[s0:s0 + chunk]
        r = len(o)
        z = np.abs(d) < 1e-15
        with np.errstate(divide="ignore", invalid="ignore"):
            inv = np.where(z, 0.0, 1.0 / np.where(z, 1.0, d))
            t1 = (amin[None] - o[:, None]) * inv[:, None]
            t2 = (amax[None] - o[:, None]) * inv[:, None]
        tmin = np.minimum(t1, t2)
        tmax = np.maximum(t1, t2)
        for ax in range(3):
            zm = z[:, ax]
            if zm.any():
                outside = ((o[:, ax][:, None] < amin[None, :, ax]) |
                           (o[:, ax][:, None] > amax[None, :, ax]))
                tmin[:, :, ax][zm] = np.where(outside, np.inf, -np.inf)[zm]
                tmax[:, :, ax][zm] = np.where(outside, -np.inf, np.inf)[zm]
        enter = tmin.max(axis=2)
        leave = tmax.min(axis=2)
        cand = (leave >= enter) & (leave > eps)
        ri, ci = np.where(cand)
        if len(ri) == 0:
            continue
        v0 = v0p[ci]
        e1 = e1p[ci]
        e2 = e2p[ci]
        dr = d[ri]
        h = np.cross(dr, e2)
        a = np.einsum("ij,ij->i", e1, h)
        ok = np.abs(a) > 1e-14
        f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
        s = o[ri] - v0
        u = f * np.einsum("ij,ij->i", s, h)
        q = np.cross(s, e1)
        v = f * np.einsum("ij,ij->i", q, dr)
        t = f * np.einsum("ij,ij->i", q, e2)
        hit = ok & (t > eps) & (u >= -1e-9) & (u <= 1 + 1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)
        if not hit.any():
            continue
        ri_h, ci_h, t_h = ri[hit], ci[hit], t[hit]
        for rr in np.unique(ri_h):
            sel = ri_h == rr
            k = int(np.argmin(t_h[sel]))
            tt = float(t_h[sel][k])
            if tt < out_t[s0 + rr]:
                out_t[s0 + rr] = tt
                out_idx[s0 + rr] = int(ci_h[sel][k])
    return out_idx, out_t


def ray_first_hit(prep, origin, direction, eps=1e-9):
    """单条射线版本：返回 (最近命中三角下标, t)；无命中 = (-1, inf)。"""
    idx, t = rays_first_hit(prep, np.asarray(origin, float)[None, :],
                            np.asarray(direction, float)[None, :], eps=eps, chunk=1)
    return int(idx[0]), float(t[0])


def sphere_dirs(n):
    """球面均布的 n 个方向（Fibonacci 半球法，确定性）。"""
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    theta = np.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(theta) * np.sin(phi),
                     np.sin(theta) * np.sin(phi),
                     np.cos(phi)], axis=1)