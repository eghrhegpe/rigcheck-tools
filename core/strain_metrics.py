# -*- coding: utf-8 -*-
"""三角形应变张量检测（Experiment D，纯 numpy，不依赖 bpy）。

对每个三角形用边长 Gram 矩阵求局部 2×2 变形梯度平方奇异值：
  C = (Dmᵀ Dm)⁻¹ (Dsᵀ Ds)
主拉伸 s1,s2 = sqrt(eig(C))，因此对任意 3D 旋转严格不变；
可区分拉伸(s1)、压缩(s2)、剪切(s1-s2 / 各向异性)与面积变化(det ratio)。
"""
from __future__ import annotations

import math

import numpy as np

_EPS = 1e-12
_NEUTRAL = {"valid": False, "stretch_max": 1.0, "compression_min": 1.0,
            "shear": 0.0, "anisotropy": 0.0, "area_ratio": 1.0,
            "singular_values": [1.0, 1.0]}


def _tri3(x):
    a = np.asarray(x, dtype=np.float64)
    if a.shape == (3, 2):
        a = np.hstack([a, np.zeros((3, 1), dtype=np.float64)])
    if a.shape != (3, 3):
        raise ValueError("triangle must be 3 points in 2D/3D: %r" % (a.shape,))
    return a


def triangle_strain(rest_tri, def_tri):
    """返回单三角形应变度量；退化三角形返回 valid=False 的中性值。"""
    r = _tri3(rest_tri)
    p = _tri3(def_tri)
    dm = np.column_stack([r[1] - r[0], r[2] - r[0]])
    ds = np.column_stack([p[1] - p[0], p[2] - p[0]])
    gm = dm.T @ dm
    gs = ds.T @ ds
    if float(np.linalg.det(gm)) <= _EPS:
        return dict(_NEUTRAL, singular_values=list(_NEUTRAL["singular_values"]))
    try:
        c = np.linalg.solve(gm, gs)
        eig = np.linalg.eigvals(c)
    except np.linalg.LinAlgError:
        return dict(_NEUTRAL, singular_values=list(_NEUTRAL["singular_values"]))
    if np.max(np.abs(np.imag(eig))) > 1e-6:
        return dict(_NEUTRAL, singular_values=list(_NEUTRAL["singular_values"]))
    vals = np.clip(np.sort(np.real(eig))[::-1], 0.0, None)
    s1, s2 = math.sqrt(float(vals[0])), math.sqrt(float(vals[1]))
    area_ratio = math.sqrt(max(float(np.linalg.det(gs) / np.linalg.det(gm)), 0.0))
    return {
        "valid": True,
        "stretch_max": s1,
        "compression_min": s2,
        "shear": s1 - s2,
        "anisotropy": math.log(s1 / max(s2, _EPS)) if s1 > _EPS else 0.0,
        "area_ratio": area_ratio,
        "singular_values": [s1, s2],
    }


def mesh_triangle_strains(rest_vertices, def_vertices, triangles, triangle_ids=None):
    """逐三角形应变；返回 list[dict]（含 triangle_id），退化三角形保留 valid=False。"""
    rv = np.asarray(rest_vertices, dtype=np.float64)
    dv = np.asarray(def_vertices, dtype=np.float64)
    out = []
    for k, tri in enumerate(triangles or ()):
        ti = int(triangle_ids[k]) if triangle_ids is not None else int(k)
        idx = [int(i) for i in tri]
        row = triangle_strain(rv[idx], dv[idx])
        row["triangle_id"] = ti
        out.append(row)
    return out


def _quantile(vals, q):
    if not vals:
        return 0.0
    a = sorted(float(v) for v in vals)
    if len(a) == 1:
        return a[0]
    pos = (len(a) - 1) * float(q)
    lo = int(math.floor(pos)); hi = int(math.ceil(pos))
    w = pos - lo
    return a[lo] * (1.0 - w) + a[hi] * w


def strain_stats(rows, stretch_p99_threshold=1.2, shear_p99_threshold=0.35):
    """按三角形集合聚合应变（与三角形顺序/材质拆件无关），并给出最差三角形。"""
    valid = [r for r in (rows or ()) if r.get("valid", True)]
    if not valid:
        return {"triangles": 0, "valid_triangles": 0, "stretch_p99": 1.0,
                "stretch_max": 1.0, "compression_min": 1.0, "shear_max": 0.0,
                "shear_p99": 0.0, "area_ratio_min": 1.0, "area_ratio_max": 1.0,
                "worst": None, "over_threshold": 0}
    s1 = [float(r["stretch_max"]) for r in valid]
    s2 = [float(r["compression_min"]) for r in valid]
    sh = [float(r["shear"]) for r in valid]
    ar = [float(r["area_ratio"]) for r in valid]
    worst = max(valid, key=lambda r: (float(r["stretch_max"]), -int(r.get("triangle_id", 0))))
    over = sum(1 for r in valid
               if float(r["stretch_max"]) > stretch_p99_threshold
               or float(r["shear"]) > shear_p99_threshold
               or float(r["compression_min"]) < 1.0 / max(stretch_p99_threshold, _EPS))
    return {
        "triangles": len(rows or ()),
        "valid_triangles": len(valid),
        "stretch_p99": _quantile(s1, 0.99),
        "stretch_max": max(s1),
        "compression_min": min(s2),
        "shear_max": max(sh),
        "shear_p99": _quantile(sh, 0.99),
        "area_ratio_min": min(ar),
        "area_ratio_max": max(ar),
        "worst": dict(worst),
        "over_threshold": over,
    }


def strain_defects(rest_vertices, def_vertices, triangles, *,
                   mesh="", part="", frame=0, triangle_ids=None,
                   stretch_threshold=1.2, shear_threshold=0.35,
                   dominant_bones=None, weight_gradient=None):
    """输出证据结构 Defect(part, frame, triangle_id, stretch/compression/shear, ...)。"""
    rows = mesh_triangle_strains(rest_vertices, def_vertices, triangles, triangle_ids)
    defects = []
    for k, r in enumerate(rows):
        if not r.get("valid", True):
            continue
        if not (r["stretch_max"] > stretch_threshold or r["shear"] > shear_threshold
                or r["compression_min"] < 1.0 / max(stretch_threshold, _EPS)):
            continue
        ti = int(r.get("triangle_id", k))
        defects.append({
            "kind": "strain", "mesh": mesh, "part": part, "frame": int(frame),
            "triangle_id": ti, "stretch_max": round(float(r["stretch_max"]), 4),
            "compression_min": round(float(r["compression_min"]), 4),
            "shear": round(float(r["shear"]), 4),
            "area_ratio": round(float(r["area_ratio"]), 4),
            "dominant_bones": list((dominant_bones or {}).get(ti, [])),
            "weight_gradient": (weight_gradient or {}).get(ti),
        })
    return defects
