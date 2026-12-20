# -*- coding: utf-8 -*-
"""core/arm/weight_core.py — 手臂距离场刷权重的纯 numpy 数学核心。

从 `tools/weight/weight_arm.py`（§二十.163）拆出：不碰 bpy / mesh / 文件系统，
只接收 numpy 顶点坐标与骨段，返回距离矩阵、归一权重与窗口过渡系数。
bpy 采集、顶点组写回、渲染仍留在 `weight_arm.py`。
"""
from __future__ import annotations

import numpy as np


def dist_seg(pts, h, t):
    """点集到线段 h→t 的最短距离（端点夹紧；零长段退化为点到点）。"""
    ht = t - h
    L2 = float(ht @ ht)
    if L2 < 1e-12:
        return np.linalg.norm(pts - h, axis=1)
    u = np.clip(((pts - h) @ ht) / L2, 0.0, 1.0)[:, None]
    return np.linalg.norm(pts - (h + u * ht), axis=1)


def side_anchor_mask(names, side_of, anchor=None):
    """候选骨允许掩码：.L 只服务左侧、.R 只服务右侧；锚骨不参与距离竞争。"""
    allow = np.ones((len(side_of), len(names)), dtype=bool)
    for j, k in enumerate(names):
        if k.endswith(".L"):
            allow[:, j] = side_of > 0
        elif k.endswith(".R"):
            allow[:, j] = side_of < 0
    if anchor and anchor in names:
        allow[:, names.index(anchor)] = False
    return allow


def distance_matrix(pts, names, segs, side_of, anchor=None):
    """(n, nb) 距离矩阵；同侧/锚骨规则之外的列填 inf。"""
    D = np.stack([dist_seg(pts, *segs[k]) for k in names], 1)
    return np.where(side_anchor_mask(names, side_of, anchor), D, np.inf)


def inverse_distance_weights(Dm, in_scope, power=4.0, topk=2):
    """作用域内按 1/(d+1e-4)^power 取权重，top-k 截断后逐行归一。"""
    W = np.zeros_like(Dm, dtype=float)
    W[in_scope] = 1.0 / np.power(
        np.where(np.isfinite(Dm[in_scope]), Dm[in_scope], 1e6) + 1e-4, power)
    if topk < W.shape[1]:
        idx = np.argpartition(-W, topk, axis=1)[:, topk:]
        np.put_along_axis(W, idx, 0.0, axis=1)
    s = W.sum(1, keepdims=True)
    s[s == 0] = 1.0
    return W / s


def shoulder_window(vcoord, vsh, dlat, half_v=0.07, lat_lo=0.040, lat_hi=0.21, edge=0.02):
    """肩带窗口：竖向二次衰减 × 横向线性羽化（边界 0.040/0.21 外硬零）。"""
    v = np.asarray(vcoord, dtype=float)
    d = np.asarray(dlat, dtype=float)
    m_v = np.clip(1.0 - (np.abs(v - vsh) / half_v) ** 2, 0.0, 1.0)
    m_d = np.clip(np.minimum((d - lat_lo) / edge, (lat_hi - d) / edge), 0.0, 1.0)
    return m_v * m_d


def elbow_blend_t(dlat, e_d, ebl):
    """肘部跨骨混合系数 t∈[0,1]：以 e_d 为中心、半宽 ebl 的窗口内 smoothstep。"""
    if ebl <= 0:
        return np.zeros_like(np.asarray(dlat, dtype=float))
    t = np.clip((np.asarray(dlat, dtype=float) - (e_d - ebl)) / max(1e-6, 2 * ebl), 0.0, 1.0)
    return t * t * (3 - 2 * t)