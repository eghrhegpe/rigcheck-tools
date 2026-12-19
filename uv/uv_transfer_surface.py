# -*- coding: utf-8 -*-
"""uv_transfer_surface.py — 高模表面 → 低模角点的 OBJ 级 UV 迁移。

既有 `uv_transfer.py` 要求目标面是源面的**精确子集**（顶点坐标键匹配），
`uv_swap_core.py` 只做**同拓扑**装回；Decimate 后低模拓扑已变，两者都不适用。
本模块走表面对应：低模每个顶点在高模表面找最近点，按重心坐标插值高模角点 UV。

口径与边界处理：
  - 最近点用 trimesh `ProximityQuery.on_surface`（closest_point + 三角索引 + 距离）；
    重心坐标由最近点在三角内解析求解（与 `uv_swap_core._bary3` 同公式）。
  - 角点到高模表面距离 > `max_dist`（默认按包围盒对角比例）→ 标记 `uncovered`，
    UV 写 NaN，**不臆造** UV；下游测量据此剔除。
  - 跨 chart 面：低模面三个角点落到高模**不同 chart**（UV 不连续分量）上即标记
    `cross_chart_faces`；跨缝面比例在复用指标里汇总。
  - 本模块纯 numpy + trimesh，不 import bpy，可在普通 python 下单测。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402


def read_obj_uv(path):
    """读 OBJ 为 (V, F, UV_corner)；UV_corner 形状 (nf, 3, 2)，0-based。

    多边形扇形三角化；缺 vt 的角点记 (-1, -1)。
    """
    V, VT, F, FT = [], [], [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("v "):
            V.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("vt "):
            VT.append([float(x) for x in line.split()[1:3]])
        elif line.startswith("f "):
            vs, ts = [], []
            for tok in line.split()[1:]:
                q = tok.split("/")
                v = int(q[0])
                vs.append(v if v > 0 else len(V) + v + 1)
                if len(q) > 1 and q[1]:
                    t = int(q[1])
                    ts.append(t if t > 0 else len(VT) + t + 1)
                else:
                    ts.append(0)
            if len(vs) == 3:
                F.append(vs)
                FT.append(ts)
            elif len(vs) > 3:
                for k in range(1, len(vs) - 1):
                    F.append([vs[0], vs[k], vs[k + 1]])
                    FT.append([ts[0], ts[k], ts[k + 1]])
    V = np.array(V, float)
    VT = np.array(VT, float)
    F = np.array(F, int) - 1
    FT = np.array(FT, int) - 1
    UV = np.zeros((len(F), 3, 2))
    for fi in range(len(F)):
        for ki in range(3):
            ti = FT[fi, ki]
            UV[fi, ki] = VT[ti] if ti >= 0 else np.nan
    return V, F, UV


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


def _high_chart_root(F, UV, atol=1e-6):
    """高模按 UV 连续性并 chart：共享边且两端角点 UV 相等则同 chart。

    返回 root[fi]（连通分量编号）。口径与 uv_peek 岛连通一致，这里独立用边并查集实现。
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


def transfer_surface(Vh, Fh, UVh, Vl, Fl, max_dist=None, bbox_diag=None):
    """把高模角点 UV 迁移到低模角点。

    参数
    ----
    Vh, Fh : 高模顶点 / 三角面（0-based）
    UVh    : (nf, 3, 2) 高模逐角点 UV
    Vl, Fl : 低模顶点 / 三角面
    max_dist : uncovered 距离阈值；缺省取 bbox_diag 的 0.5%
    bbox_diag : 高模包围盒对角（缺省自算）

    返回
    ----
    dict(low_uv (nl,2) 逐顶点 UV, uncovered (nl,), tri_id (nl,), dist (nl,),
         cross_chart_faces (nf,), chart_root (nh,))
    """
    import trimesh

    n_l = len(Vl)
    if bbox_diag is None:
        bbox_diag = float(np.linalg.norm(np.ptp(Vh, axis=0))) if len(Vh) else 1.0
    if max_dist is None:
        max_dist = 0.005 * bbox_diag

    mesh = trimesh.Trimesh(vertices=Vh, faces=Fh, process=False)
    q = trimesh.proximity.ProximityQuery(mesh)
    closest, dist, tri_id = q.on_surface(Vl)

    chart_root = _high_chart_root(Fh, UVh)
    low_uv = np.full((n_l, 2), np.nan)
    uncovered = np.zeros(n_l, bool)
    low_chart = np.full(n_l, -1, int)

    for li in range(n_l):
        if dist[li] > max_dist:
            uncovered[li] = True
            continue
        tri = Fh[tri_id[li]]
        bary = _barycentric(closest[li], Vh[tri[0]], Vh[tri[1]], Vh[tri[2]])
        if bary is None:
            uncovered[li] = True
            continue
        bary = np.clip(bary, 0.0, 1.0)
        bary = bary / bary.sum()
        low_uv[li] = bary @ UVh[tri_id[li]]
        low_chart[li] = chart_root[tri_id[li]]

    cross = np.zeros(len(Fl), bool)
    for fi, f in enumerate(Fl):
        roots = {low_chart[v] for v in f if not uncovered[v]}
        if len(roots) > 1:
            cross[fi] = True

    return dict(low_uv=low_uv, uncovered=uncovered, tri_id=tri_id, dist=dist,
                cross_chart_faces=cross, chart_root=chart_root)
