# -*- coding: utf-8 -*-
"""mesh_guard.py — 改件前后必须过的两条几何卫生判据（纯 numpy，不碰 bpy）

为什么单独立一块（ADR-009 §二十.65 十九补八）：
  「6 指」三种处置里，有两种能把指尖数从 6 做成 5，代价却落在几何上——朝邻指位移留下
  p95 2.87× 的边长比与 2 处自交，仿射压扁把 p95 推到 4.37×。判据只看「数对不对」时，
  这些改法都是「改善」。所以把卫生判据抽成独立模块，处置器与闸门共用同一份实现：

    ratio_stats      触边 max(old/new, new/old) 的 median / p95 / max
    near_nonadjacent 移动点 tol 内非邻接顶点命中数（自交/折叠粗检）
    verdict          p95 ≤ 1.30 且自交 0 才算 PASS

口径边界：自交是**顶点邻近**粗检，不做三角形-三角形求交；细长三角形斜穿不会被抓到。
边长比只统计「有顶点移动过的边」，未动区域不参与——所以基线必须同拓扑，否则索引错位。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

P95_MAX = 1.30


def ratio_stats(P0, P1, E, moved):
    """触边的边长变化比统计。moved 为空时返回 edges=0（没有改动就不该被判据打分）。"""
    mv = set(int(i) for i in moved)
    if not mv:
        return {"edges": 0, "median": 1.0, "p95": 1.0, "max": 1.0}
    L0 = np.linalg.norm(P0[E[:, 0]] - P0[E[:, 1]], axis=1)
    L1 = np.linalg.norm(P1[E[:, 0]] - P1[E[:, 1]], axis=1)
    t = np.array([(int(a) in mv) or (int(b) in mv) for a, b in E])
    if not t.any():
        return {"edges": 0, "median": 1.0, "p95": 1.0, "max": 1.0}
    r = np.sort(np.maximum(L1[t] / np.maximum(L0[t], 1e-9), L0[t] / np.maximum(L1[t], 1e-9)))
    return {"edges": int(t.sum()), "median": round(float(np.median(r)), 2),
            "p95": round(float(r[min(int(0.95 * len(r)), len(r) - 1)]), 2),
            "max": round(float(r[-1]), 2)}


def near_nonadjacent(P, E, moved, tol=0.002):
    """移动点到非邻接顶点的过近命中数。网格哈希，邻居格 ±1 扫。"""
    mv = [int(i) for i in moved]
    if not mv:
        return 0
    adj = {}
    for a, b in E:
        adj.setdefault(int(a), set()).add(int(b))
        adj.setdefault(int(b), set()).add(int(a))
    cell = tol * 2.0
    grid = {}
    for i, p in enumerate(P):
        grid.setdefault(tuple((p // cell).astype(int)), []).append(i)
    bad = 0
    for v in mv:
        c = tuple((P[v] // cell).astype(int))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in grid.get((c[0] + dx, c[1] + dy, c[2] + dz), ()):
                        if j == v or j in adj.get(v, ()):
                            continue
                        if np.linalg.norm(P[j] - P[v]) < tol:
                            bad += 1
    return bad


def moved_indices(P0, P1, eps=1e-4):
    """坐标变化超过 eps（默认 0.1mm）的顶点。"""
    return [int(i) for i in np.where(np.linalg.norm(P1 - P0, axis=1) > eps)[0]]


def verdict(stats, self_int, p95_max=P95_MAX):
    """两条卫生判据的合成判词。给 JSON 和台面打印共用。"""
    ok = bool(stats.get("edges", 0) == 0) or (float(stats.get("p95", 1.0)) <= p95_max and int(self_int) == 0)
    why = []
    if stats.get("edges", 0) and float(stats.get("p95", 1.0)) > p95_max:
        why.append("边长比 p95 %.2f× > %.2f×" % (float(stats.get("p95", 1.0)), p95_max))
    if int(self_int) > 0:
        why.append("自交命中 %d" % int(self_int))
    return {"ok": ok, "verdict": "PASS" if ok else "FAIL",
            "why": why or ["未改顶点" if stats.get("edges", 0) == 0 else "p95 %.2f× 且自交 0"
                           % float(stats.get("p95", 1.0))]}
