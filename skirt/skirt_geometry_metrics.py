"""skirt_geometry_metrics.py — 面几何量与 1 环邻面一致性的逐帧计算。零 bpy，纯 numpy。

只做「算」，不做「判」：这里不出现阈值语义，判档在 temporal_analysis.py，阈值在
thresholds.py。这样同一套量可以拿去画图、做回归、换门。

邻面一致性一律按**共边**（三角面的 1 环）算，只共顶点的不算——蝶形顶点周围
两条边可能夹着完全反向的面，把它们混进来会把正常的针状构造误判成反目。
"""
from __future__ import annotations

import numpy as np


def face_geometry(co, tri):
    """世界坐标 → (面积 m², 单位法线, 是否有效)。面积为零的面法线取 0 向量。"""
    co = np.asarray(co, dtype=float)
    tri = np.asarray(tri)
    p0, p1, p2 = co[tri[:, 0]], co[tri[:, 1]], co[tri[:, 2]]
    cr = np.cross(p1 - p0, p2 - p0)
    area = np.linalg.norm(cr, axis=1) / 2.0
    n = cr / (np.linalg.norm(cr, axis=1, keepdims=True) + 1e-18)
    return area, n, area > 1e-12


def edge_cos(nu, pairs):
    """每条共边两侧面的 cos（逐边）。"""
    ea, eb = pairs
    return (nu[ea] * nu[eb]).sum(1)


def _per_face_min(values, faces, n_faces):
    out = np.full(n_faces, np.inf)
    np.minimum.at(out, faces, values)
    out[~np.isfinite(out)] = np.nan
    return out


def face_min_cos(cos_edge, pairs, n_faces):
    """每个面与 1 环邻面的最小 cos + 参与的边数（无邻面时为 nan / 0）。"""
    ea, eb = pairs
    faces = np.concatenate([ea, eb])
    vals = np.concatenate([cos_edge, cos_edge])
    mn = _per_face_min(vals, faces, n_faces)
    cnt = np.zeros(n_faces, dtype=np.int64)
    np.add.at(cnt, faces, 1)
    return mn, cnt


def face_min_cos_below(cos_edge, pairs, n_faces, thr):
    """只看 cos 低于 thr 的边：每面这类边的最小 cos 与条数。"""
    ea, eb = pairs
    bad = cos_edge < thr
    faces = np.concatenate([ea[bad], eb[bad]])
    vals = np.concatenate([cos_edge[bad], cos_edge[bad]])
    mn = _per_face_min(vals, faces, n_faces) if faces.size else np.full(n_faces, np.nan)
    cnt = np.zeros(n_faces, dtype=np.int64)
    if faces.size:
        np.add.at(cnt, faces, 1)
    return mn, cnt


def edge_cos_blame(cos_edge, pairs, n_faces):
    """每个面「最差的那条邻边」是哪条、对面是谁——报告里要能指到邻居。"""
    ea, eb = pairs
    faces = np.concatenate([ea, eb])
    vals = np.concatenate([cos_edge, cos_edge])
    other = np.concatenate([eb, ea])
    order = np.lexsort((vals, faces))
    faces_s, vals_s, other_s = faces[order], vals[order], other[order]
    first = np.searchsorted(faces_s, np.arange(n_faces), side="left")
    ok = first < len(faces_s)
    nb = np.full(n_faces, -1, dtype=np.int64)
    mn = np.full(n_faces, np.nan)
    idx = first[ok]
    # 只有落在同一面号上才算（searchsorted 可能指向下一个面）
    same = faces_s[idx] == np.arange(n_faces)[ok]
    nb[ok] = np.where(same, other_s[np.minimum(idx, len(other_s) - 1)], -1)
    mn[ok] = np.where(same, vals_s[np.minimum(idx, len(vals_s) - 1)], np.nan)
    return mn, nb


def face_min_masked(edge_vals, pairs, n_faces):
    """只看被掩码选中的边（其余为 nan）：每面的最小值，没有选中边则 nan。"""
    ea, eb = pairs
    v = np.concatenate([edge_vals, edge_vals])
    f = np.concatenate([ea, eb])
    ok = np.isfinite(v)
    out = np.full(n_faces, np.inf)
    if ok.any():
        np.minimum.at(out, f[ok], v[ok])
    out[~np.isfinite(out)] = np.nan
    return out


def neighbor_flag_frac(flag, pairs, n_faces):
    """1 环邻面里「自身也被标记」的比例。整片一起翻时这个值会接近 1。"""
    ea, eb = pairs
    faces = np.concatenate([ea, eb])
    vals = np.concatenate([flag[eb], flag[ea]]).astype(float)
    tot = np.zeros(n_faces)
    hit = np.zeros(n_faces)
    np.add.at(tot, faces, 1.0)
    np.add.at(hit, faces, vals)
    return np.where(tot > 0, hit / np.maximum(tot, 1.0), 0.0)


def face_min_dc(ce_now, ce_rest, pairs, n_faces):
    """每个面 1 环边上 cos 相对 rest 的最负恶化量（Δc = c_now - c_rest）。"""
    dc = ce_now - ce_rest
    m1 = np.minimum(*pairs)
    m2 = np.maximum(*pairs)
    out = np.full(n_faces, 9e9)
    np.minimum.at(out, m1, dc)
    np.minimum.at(out, m2, dc)
    return np.where(out < 9e9, out, np.nan)
