# -*- coding: utf-8 -*-
"""shot_framing.py — 验收视图的取景与方向几何（纯计算，不 import bpy）

被 `shot_turnaround.py`（blender 侧）与测试共用。为什么单独一支：正交取景的口径
（框多大、q34 从哪来）属于「图为什么长这样」的可测部分，不该只活在 blender 进程里。

取景口径（对齐行为）：正交框边长 = max(相机右轴投影宽, 世界上轴投影高) × margin。
- 立姿角色（宽 1.0 / 高 1.8）：正面由高决定，四视图同档；
- T-pose 扶手（宽 3.0）：正面必须放横向，否则手被裁；
- q34（front/right 45° 平分）：投影宽 ≈ (宽+深)/√2，高不变——高仍是唯一大头，
  所以 q34 与四视图取同一档视野，才谈得上「同尺度可比」。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

UP = np.array([0.0, 0.0, 1.0])


def q34_dir(front_dir, side_dir) -> np.ndarray:
    """front 与 side 的水平 45° 平分向（单位向量，z 恒 0）。"""
    f = np.asarray(front_dir, float).copy()
    s = np.asarray(side_dir, float).copy()
    f[2] = s[2] = 0.0
    out = f + s
    n = float(np.linalg.norm(out))
    if n < 1e-6:                      # 退化（front 与 side 反向）时退回 front
        out = f
        n = float(np.linalg.norm(out)) or 1.0
    return out / n


def ortho_frame(direction, spans, margin: float = 1.15) -> float:
    """direction 视角下的正交框边长（世界单位）。spans = 包围盒三轴跨度。"""
    d = np.asarray(direction, float)
    n = float(np.linalg.norm(d))
    d = d / n if n > 1e-6 else np.array([0.0, -1.0, 0.0])
    right = np.cross(d, UP)
    rn = float(np.linalg.norm(right))
    right = right / rn if rn > 1e-6 else np.array([1.0, 0.0, 0.0])
    up = np.cross(right, d)           # 与视线、右轴正交（近似世界 +Z，俯仰为 0 时相等）
    w = float(sum(abs(spans[i]) * abs(right[i]) for i in range(3)))
    h = float(sum(abs(spans[i]) * abs(up[i]) for i in range(3)))
    return float(max(w, h, 1e-6)) * margin


def max_disp_mm(rest: dict, now: dict) -> float:
    """两套顶点快照（对象名 → 世界坐标列表，单位米）之间的最大位移，返回毫米。

    用于「摆姿到底动没动」自检：0 就是没动（局部欧拉被约束覆盖 / 骨名错），
    0.03m 这种量级换算成 30mm 才与图上的 mm 口径一致。"""
    dmax = 0.0
    for name, pts in rest.items():
        cur = now.get(name) or ()
        for a, b in zip(pts, cur):
            dx = a[0] - b[0]
            dy = a[1] - b[1]
            dz = a[2] - b[2]
            d = dx * dx + dy * dy + dz * dz
            if d > dmax:
                dmax = d
    return float(dmax) ** 0.5 * 1000.0
