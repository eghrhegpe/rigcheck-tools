# -*- coding: utf-8 -*-
"""seam_core.py — 切袖缝的三条几何口径（**纯 numpy，不碰 bpy**）

口径与读数定义只此一处：`papers/sleeve_seam_probe.py`（只读测量）与
`papers/sleeve_seam_cut.py`（真切）都从这里取，避免"量的口径"和"切的口径"漂移。

三条口径：
  A `mask_dist`     顶点到臂链骨段最近距离 < r
  B `mask_shoulder` |x| > 肩根 |x| 的 k 倍（T 姿源有效；A 姿会把前襟算进来）
  C `mask_elbow`    沿前臂轴的正半空间（肘外为袖），左右臂取较大者
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

from rigcheck_util import seg_dist


def arm_chain_bones(arm_bones: dict) -> list:
    """从 {骨名: (head, tail)} 里挑臂链（只看 DEF-shoulder/upper_arm/forearm/hand）。"""
    keep = []
    for name, (h, t) in arm_bones.items():
        if not name.startswith("DEF-"):
            continue
        if name[4:].split(".")[0] in ("shoulder", "upper_arm", "forearm", "hand"):
            keep.append((np.array(h, dtype=np.float64), np.array(t, dtype=np.float64)))
    return keep


def mask_dist(W, arm_bones, r_mm=50.0):
    dmin = np.full(len(W), np.inf)
    for h, t in arm_chain_bones(arm_bones):
        dmin = np.minimum(dmin, seg_dist(W, h, t))
    return dmin < (r_mm / 1000.0)


def shoulder_x0(arm_bones, k=0.6):
    xs = [0.5 * (np.array(h)[0] + np.array(t)[0])
          for name, (h, t) in arm_bones.items() if name.startswith("DEF-shoulder")]
    return float(np.mean(np.abs(xs))) * k if xs else 0.0


def mask_shoulder(W, arm_bones, k=0.6):
    x0 = shoulder_x0(arm_bones, k)
    return np.abs(W[:, 0]) > abs(x0)


def elbow_axes(arm_bones):
    """左右前臂轴（右臂由左臂镜像 x；缺左臂则退化为空）。"""
    for name, (h, t) in arm_bones.items():
        if name.startswith("DEF-forearm.L"):
            h = np.array(h, dtype=np.float64)
            ax = (np.array(t, dtype=np.float64) - h)
            ax = ax / max(1e-9, np.linalg.norm(ax))
            return h, ax, ax * np.array([-1.0, 1.0, 1.0])
    return None, None, None


def mask_elbow(W, arm_bones):
    h, ax, axR = elbow_axes(arm_bones)
    if h is None:
        return np.zeros(len(W), dtype=bool)
    proj = np.maximum((W - h) @ ax, (W - h) @ axR)
    return proj > 0.0


def seam_stats(mask, edges, W):
    """跨界边数 + 缝长(mm)：一条边两端分属两侧即为切口边。"""
    cross = mask[edges[:, 0]] != mask[edges[:, 1]]
    if not cross.any():
        return 0, 0.0
    e = edges[cross]
    L = np.linalg.norm(W[e[:, 0]] - W[e[:, 1]], axis=1) * 1000.0
    return int(cross.sum()), float(L.sum())


def candidates(rows):
    """筛件规则：uv 岛=1 且 C 口径袖占比 25–55% 且顶点 ≥500（少于 500 的多是碎件）。"""
    return [r["part"] for r in rows
            if r["uv_islands"] == 1 and 25.0 <= r["share_c"] <= 55.0 and r["verts"] >= 500]
