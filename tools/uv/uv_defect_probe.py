# -*- coding: utf-8 -*-
"""uv_defect_probe.py — 面级 UV 缺陷掩码探针（供局部修复算子消费）。

只做纯 numpy 判定，不绑定 Blender；缺陷类型：
  - flipped    ：UV 有向面积为负（绕序翻折）；
  - out_canvas ：角点 UV 落在 [0,1] 画布之外；
  - needle     ：针状面（最长 UV 边² / UV 面积 > aspect_thr）；
  - distorted  ：面积畸变比超出 distort_thr（3D/UV 面积比，按全体中位数归一）。

产物格式（可被修复算子直接消费）：
  - defect_faces ：缺陷面 0-based 序号清单（升序）；
  - faces        ：各类缺陷布尔掩码；
  - defect_area_frac：缺陷面 3D 面积 / 总 3D 面积；
  - 逐面 area3 / area2 / aspect / ratio 数组。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402

EPS = 1e-12


def _uv_signed_areas(UV):
    """逐面 UV 有向面积（0.5 叉积）；翻折判据与面积口径共用这一份计算。"""
    out = np.zeros(len(UV))
    for fi, uv in enumerate(UV):
        du = uv[1] - uv[0]
        dv = uv[2] - uv[0]
        out[fi] = 0.5 * (du[0] * dv[1] - du[1] * dv[0])
    return out


def _face_geometry(V, F, UV):
    """逐面 3D 面积、UV 有向面积与针状 aspect。"""
    n = len(F)
    a3 = np.zeros(n)
    signed2 = _uv_signed_areas(UV)
    aspect = np.zeros(n)
    for fi, f in enumerate(F):
        p = V[f]
        uv = UV[fi]
        a = p[1] - p[0]
        b = p[2] - p[0]
        nrm = np.cross(a, b)
        a3[fi] = 0.5 * np.linalg.norm(nrm)
        a2 = abs(signed2[fi])
        edges = [np.linalg.norm(uv[(k + 1) % 3] - uv[k]) for k in range(3)]
        longest = max(edges)
        if a2 > EPS:
            aspect[fi] = longest * longest / (2.0 * a2)
        else:
            aspect[fi] = np.inf
    return a3, signed2, aspect


def _face_areas(V, F, UV):
    """兼容返回 (3D 面积, |UV 面积|, aspect)。"""
    a3, signed2, aspect = _face_geometry(V, F, UV)
    return a3, np.abs(signed2), aspect


def _tri_fill_mask(uv, G):
    """返回三角 UV 在 G×G 栅格内的填充掩膜（重心判定，与 uv_raster_coverage 同口径）。"""
    if np.any(np.isnan(uv)):
        return None
    minx, maxx = uv[:, 0].min(), uv[:, 0].max()
    miny, maxy = uv[:, 1].min(), uv[:, 1].max()
    if maxx < 0 or minx > 1 or maxy < 0 or miny > 1:
        return None
    x0 = max(0, int(np.floor(minx * G)))
    x1 = min(G - 1, int(np.ceil(maxx * G)))
    y0 = max(0, int(np.floor(miny * G)))
    y1 = min(G - 1, int(np.ceil(maxy * G)))
    if x1 < x0 or y1 < y0:
        return None
    xs = (np.arange(x0, x1 + 1) + 0.5) / G
    ys = (np.arange(y0, y1 + 1) + 0.5) / G
    XX, YY = np.meshgrid(xs, ys)
    ax, ay = uv[0]
    bx, by = uv[1]
    cx, cy = uv[2]
    d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
    if abs(d) < 1e-12:
        return None
    l1 = ((by - cy) * (XX - cx) + (cx - bx) * (YY - cy)) / d
    l2 = ((cy - ay) * (XX - cx) + (ax - cx) * (YY - cy)) / d
    l3 = 1 - l1 - l2
    m = (l1 >= -1e-9) & (l2 >= -1e-9) & (l3 >= -1e-9)
    return (y0, y1, x0, x1, m)


def _overlap_mask(F, UV, res=256, frac_thr=0.3):
    """三角填充堆叠口径的面级重叠掩码：面自身填充栅格中堆叠 ≥2 占比 > frac_thr。

    与 `uv_raster_coverage` 同重心填充口径，不使用包围盒高估；精确图集重叠率仍以
    raster_coverage 的全局读数为准，这里只挑出需要局部重展的面。
    """
    n = len(F)
    stack = np.zeros((res, res), np.uint16)
    fills = []
    for fi in range(n):
        if np.any((UV[fi] < -1e-6) | (UV[fi] > 1 + 1e-6)):
            fills.append(None)
            continue
        fill = _tri_fill_mask(UV[fi], res)
        fills.append(fill)
        if fill is not None:
            y0, y1, x0, x1, m = fill
            stack[y0:y1 + 1, x0:x1 + 1][m] += 1
    overlap = np.zeros(n, bool)
    for fi, fill in enumerate(fills):
        if fill is None:
            continue
        y0, y1, x0, x1, m = fill
        cell = stack[y0:y1 + 1, x0:x1 + 1][m]
        if cell.size == 0:
            continue
        overlap[fi] = bool((cell >= 2).sum() / cell.size > frac_thr)
    return overlap


def _out_canvas_mask(UV, canvas_eps):
    """角点含 NaN 或越出 [0,1] 容差范围的面掩码。"""
    out = np.zeros(len(UV), bool)
    for fi in range(len(UV)):
        if np.any(np.isnan(UV[fi])) or np.any((UV[fi] < -canvas_eps) | (UV[fi] > 1.0 + canvas_eps)):
            out[fi] = True
    return out


def _distortion_flags(a3, a2, distort_thr):
    """面积畸变比（按中位数归一）及畸变面掩码。"""
    n = len(a3)
    good = (a3 > EPS) & (a2 > EPS)
    ratio = np.ones(n)
    if good.any():
        raw = (a3[good] / a2[good])
        med = float(np.median(raw))
        ratio[good] = (a3[good] / a2[good]) / med
    distorted = good & ((ratio > distort_thr) | (ratio < 1.0 / distort_thr))
    distorted = distorted | ((~good) & ((a3 > EPS)))
    return ratio, distorted


_PROBE_DEFAULTS = {"aspect_thr": 1000.0, "distort_thr": 3.0, "canvas_eps": 1e-6}


def probe(V, F, UV, **opts):
    """逐面缺陷判定。

    参数
    ----
    V, F : 顶点 / 三角面（0-based）
    UV   : (nf, 3, 2) 逐角点 UV
    aspect_thr   : 针状面 aspect 阈值
    distort_thr  : 畸变比阈值（> 或 < 1/thr 判畸变）
    canvas_eps   : 画布边界容差
    以上选项均为关键字；未知选项抛 TypeError。

    返回
    ----
    dict(faces, defect_faces, defect_area_frac, area3, area2, aspect, ratio, thresholds)
    """
    extra = set(opts) - set(_PROBE_DEFAULTS)
    if extra:
        raise TypeError("uv_defect_probe.probe() unknown option(s): " + ", ".join(sorted(extra)))
    cfg = {**_PROBE_DEFAULTS, **opts}
    aspect_thr, distort_thr, canvas_eps = cfg["aspect_thr"], cfg["distort_thr"], cfg["canvas_eps"]
    a3, signed2, aspect = _face_geometry(V, F, UV)
    a2 = np.abs(signed2)
    flipped = signed2 < -EPS
    out_canvas = _out_canvas_mask(UV, canvas_eps)
    needle = aspect > aspect_thr
    overlap = _overlap_mask(F, UV)
    ratio, distorted = _distortion_flags(a3, a2, distort_thr)

    defect = flipped | out_canvas | needle | distorted | overlap
    defect_faces = sorted(np.flatnonzero(defect).tolist())
    total_area = float(a3.sum())
    defect_area_frac = float(a3[defect].sum() / total_area) if total_area > EPS else 0.0

    return dict(
        faces=dict(flipped=flipped, out_canvas=out_canvas, needle=needle,
                   distorted=distorted, overlap=overlap, defect=defect),
        defect_faces=defect_faces,
        defect_area_frac=defect_area_frac,
        area3=a3, area2=a2, aspect=aspect, ratio=ratio,
        thresholds=dict(aspect_thr=aspect_thr, distort_thr=distort_thr,
                        canvas_eps=canvas_eps),
    )
