"""core/ring_expand.py — 图邻接多环膨胀（权重平滑邻域）。"""
from __future__ import annotations


def ring_ball(seed, adj, rings):
    """从 seed 出发沿 adj 膨胀 rings 环，返回覆盖到的节点集合。"""
    ball = set(seed)
    front = set(seed)
    for _ in range(rings):
        nxt = set()
        for v in front:
            nxt |= adj.get(v, set())
        ball |= nxt
        front = nxt
    return ball
