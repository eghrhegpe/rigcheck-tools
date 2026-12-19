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

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402

EPS = 1e-12


def _face_areas(V, F, UV):
    n = len(F)
    a3 = np.zeros(n)
    a2 = np.zeros(n)
    aspect = np.zeros(n)
    for fi, f in enumerate(F):
        p = V[f]
        uv = UV[fi]
        a = p[1] - p[0]
        b = p[2] - p[0]
        nrm = np.cross(a, b)
        a3[fi] = 0.5 * np.linalg.norm(nrm)
        du = uv[1] - uv[0]
        dv = uv[2] - uv[0]
        cross2 = du[0] * dv[1] - du[1] * dv[0]
        a2[fi] = 0.5 * abs(cross2)
        edges = [np.linalg.norm(uv[(k + 1) % 3] - uv[k]) for k in range(3)]
        longest = max(edges)
        if a2[fi] > EPS:
            aspect[fi] = longest * longest / (2.0 * a2[fi])
        else:
            aspect[fi] = np.inf
    return a3, a2, aspect


def probe(V, F, UV, aspect_thr=1000.0, distort_thr=3.0, canvas_eps=1e-6):
    """逐面缺陷判定。

    参数
    ----
    V, F : 顶点 / 三角面（0-based）
    UV   : (nf, 3, 2) 逐角点 UV
    aspect_thr   : 针状面 aspect 阈值
    distort_thr  : 畸变比阈值（> 或 < 1/thr 判畸变）
    canvas_eps   : 画布边界容差

    返回
    ----
    dict(faces, defect_faces, defect_area_frac, area3, area2, aspect, ratio, thresholds)
    """
    n = len(F)
    a3, a2, aspect = _face_areas(V, F, UV)

    signed2 = np.zeros(n)
    for fi, f in enumerate(F):
        uv = UV[fi]
        du = uv[1] - uv[0]
        dv = uv[2] - uv[0]
        signed2[fi] = 0.5 * (du[0] * dv[1] - du[1] * dv[0])

    flipped = signed2 < -EPS
    out_canvas = np.zeros(n, bool)
    for fi in range(n):
        if np.any((UV[fi] < -canvas_eps) | (UV[fi] > 1.0 + canvas_eps)):
            out_canvas[fi] = True
    needle = aspect > aspect_thr

    good = (a3 > EPS) & (a2 > EPS)
    ratio = np.ones(n)
    if good.any():
        raw = (a3[good] / a2[good])
        med = float(np.median(raw))
        ratio[good] = (a3[good] / a2[good]) / med
    distorted = good & ((ratio > distort_thr) | (ratio < 1.0 / distort_thr))
    distorted = distorted | ((~good) & ((a3 > EPS)))

    defect = flipped | out_canvas | needle | distorted
    defect_faces = sorted(np.flatnonzero(defect).tolist())
    total_area = float(a3.sum())
    defect_area_frac = float(a3[defect].sum() / total_area) if total_area > EPS else 0.0

    return dict(
        faces=dict(flipped=flipped, out_canvas=out_canvas, needle=needle,
                   distorted=distorted, defect=defect),
        defect_faces=defect_faces,
        defect_area_frac=defect_area_frac,
        area3=a3, area2=a2, aspect=aspect, ratio=ratio,
        thresholds=dict(aspect_thr=aspect_thr, distort_thr=distort_thr,
                        canvas_eps=canvas_eps),
    )
