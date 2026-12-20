# -*- coding: utf-8 -*-
"""core/arm/pose_rules.py — 手臂姿态应力度量的纯 numpy 口径。

从 `pose/pose_arm_pose_sweep.py` 拆出：主轴/侧向轴识别、躯干保护区、
位移与边长拉伸统计。bpy 姿态驱动、IK 与渲染留在扫描脚本。
"""
from __future__ import annotations

import numpy as np

TORSO_V_MAX = 0.62       # 低于此归一高度视为躯干（任何手臂姿态都不许动）
TORSO_DLAT_MAX = 0.055   # 距中线小于此归一宽度视为躯干


def axes_layout(P0):
    """rest 点集 P0(n,3) → 主轴 up / 侧向 lat / 前后 dep 与尺度参数。"""
    P0 = np.asarray(P0, dtype=float)
    spans = P0.max(0) - P0.min(0)
    up = int(np.argmax(spans))
    rest_ax = [i for i in range(3) if i != up]
    lat = rest_ax[int(np.argmax([spans[i] for i in rest_ax]))]
    dep = [i for i in range(3) if i not in (up, lat)][0]
    H = float(spans[up])
    lo = float(P0[:, up].min())
    clat = (float(P0[:, lat].max()) + float(P0[:, lat].min())) / 2
    return dict(spans=spans, up=up, lat=lat, dep=dep, H=H, lo=lo, clat=clat)


def torso_mask(P0, up, lat, H, lo, clat):
    """躯干保护区布尔掩码：低处(v<0.62) 或 近中线(d<0.055)。"""
    P0 = np.asarray(P0, dtype=float)
    vcoord = (P0[:, up] - lo) / H
    dlat = np.abs(P0[:, lat] - clat) / H
    return (vcoord < TORSO_V_MAX) | (dlat < TORSO_DLAT_MAX)


def stretch_metrics(P0, cur, edges, torso):
    """位移与 rest 边长比统计；零长边不参与拉伸比（分母 >1e-6 才计）。"""
    P0 = np.asarray(P0, dtype=float)
    cur = np.asarray(cur, dtype=float)
    E = np.asarray(edges)
    disp = np.linalg.norm(cur - P0, axis=1)
    moved = disp > 1e-4
    l0 = np.linalg.norm(P0[E[:, 0]] - P0[E[:, 1]], axis=1)
    l1 = np.linalg.norm(cur[E[:, 0]] - cur[E[:, 1]], axis=1)
    ok = l0 > 1e-6
    ratio = l1[ok] / l0[ok]
    return dict(
        moved=int(moved.sum()),
        max_disp_mm=round(float(disp.max()) * 1000, 1) if disp.size else 0.0,
        torso_moved=int((moved & torso).sum()),
        torso_moved_1mm=int(((disp > 1e-3) & torso).sum()),
        stretch_p99=round(float(np.percentile(ratio, 99)), 3) if ratio.size else 1.0,
        stretch_max=round(float(ratio.max()), 3) if ratio.size else 1.0,
        compress_min=round(float(ratio.min()), 3) if ratio.size else 1.0,
    )