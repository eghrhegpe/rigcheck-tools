# -*- coding: utf-8 -*-
"""hair_arc.py — 发束脊线的参数化与取点（纯 numpy，不碰 bpy）。

合并前这份数学在四个地方各写一遍：
  hair_bind.pos_fn / hair_lock(局部) pos / hair_bind2.pos_at      —— 折线按归一参数取点
  hair_bind.arc_param / hair_bind2.arc_param / hair_lock(局部) arc_param  —— 顶点投影到折线取弧长参数

统一后：
  pos_at(pts, u)    标量 u 返 (3,)，数组 u 返 (n,3)（旧 hair_bind/hair_lock 版本用 int(np.floor(f))，
                    只吃标量；这里改成向量化，标量结果逐位不变）
  arc_param(pts, P) 每个顶点取"最近段的投影点"的归一弧长（不是逐段累加，取最近者）

语义差异（唯一一处，显式记账）：退化脊线（所有点重合、总长 0）上，hair_lock 旧闭包用
total=cum[-1]=0 会出 inf/nan，本实现用 max(total,1e-9) 得 0。实测输入（H=1.000 的
发束脊线）不存在退化，等价的随机输入下三份旧实现与本实现逐位相同。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np


def pos_at(pts, u):
    """折线上的归一参数取点：u∈[0,1] → 点。u 是数组时按行返回。"""
    pts = np.asarray(pts, dtype=float)
    f = np.clip(np.asarray(u, dtype=float), 0, 1) * (len(pts) - 1)
    i = np.floor(f).astype(int)
    j = np.minimum(i + 1, len(pts) - 1)
    w = f - i
    if np.ndim(u) == 0:
        return pts[int(i)] * (1 - w) + pts[int(j)] * w
    return pts[i] * (1 - w)[..., None] + pts[j] * w[..., None]


def arc_param(pts, P):
    """顶点 P(n,3) 各自投影到折线 pts 上，取最近那段的归一弧长 u。"""
    pts = np.asarray(pts, dtype=float)
    P = np.asarray(P, dtype=float).reshape(-1, 3)
    seglen = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    cum = np.concatenate([[0], np.cumsum(seglen)])
    total = max(cum[-1], 1e-9)
    u = np.zeros(len(P))
    best = np.full(len(P), 1e9)
    for k in range(len(pts) - 1):
        a0, a1 = pts[k], pts[k + 1]
        d = a1 - a0
        L2 = float(d @ d) or 1e-9
        tt = np.clip(((P - a0) @ d) / L2, 0, 1)
        proj = a0 + tt[:, None] * d
        dist = np.linalg.norm(P - proj, axis=1)
        uu = (cum[k] + tt * seglen[k]) / total
        m = dist < best
        best = np.where(m, dist, best)
        u = np.where(m, uu, u)
    return u
