"""skirt_metrics.py — 裙绑定的共用度量（骨局部系穿透 / 边长伸长 / 顶点位移）

被 skirt_clearance_probe.py 与 skirt_verdict.py 共用，避免两套实现漂移。
所有函数只吃 numpy 数组，不碰 bpy 状态（bpy 相关在调用侧取顶点后传入）。
"""
from __future__ import annotations

import numpy as np


def to_local(pts: np.ndarray, M: np.ndarray) -> np.ndarray:
    """世界 -> 骨骼局部（M = arm.matrix_world @ pose_bone.matrix）"""
    h = np.hstack([pts, np.ones((len(pts), 1))])
    return (np.linalg.inv(M) @ h.T).T[:, :3]


def cyl(lp: np.ndarray):
    """局部柱坐标：u=沿骨长(y)，θ=绕 y，r=半径"""
    return (lp[:, 1],
            (np.degrees(np.arctan2(lp[:, 2], lp[:, 0])) + 360) % 360,
            np.hypot(lp[:, 0], lp[:, 2]))


def pen_of(sk_l: np.ndarray, leg_l: np.ndarray, u_tol: float = 0.030,
           max_d: float = 0.050, chunk: int = 350) -> np.ndarray:
    """裙顶点陷进腿面多深（米）。两者须已在同一骨局部系。"""
    su, _, sr = cyl(sk_l)
    pen = np.zeros(len(su))
    if not len(leg_l):
        return pen
    lu, _, lr = cyl(leg_l)
    for i in range(0, len(su), chunk):
        sl = sk_l[i:i + chunk]
        d = np.linalg.norm(sl[:, None, :] - leg_l[None, :, :], axis=2)
        j = d.argmin(axis=1)
        dm = d[np.arange(len(sl)), j]
        ok = (np.abs(lu[j] - su[i:i + chunk]) < u_tol) & (dm < max_d)
        pen[i:i + chunk] = np.where(ok, lr[j] - sr[i:i + chunk], 0.0)
    return pen


def edge_arrays(edges, faces):
    """把 mesh 的边表规整成 (m,2) 顶点索引"""
    e = np.array([tuple(x.vertices) for x in edges], dtype=np.int64)
    return e


def stretch_stats(V: np.ndarray, rest: np.ndarray, e: np.ndarray, pct=99.0, min_len=0.008):
    """边长伸长：返回 (相对 p99, 相对 max, 绝对 max_mm)。

    min_len：短于该值的边不参与相对统计——粗网格上 4mm 的小边一动就是 +100%，
    但它对观感没有意义（这件裙子三角边长中位 8mm，p05 只有 3mm）。
    """
    l0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
    l1 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
    dl = (l1 - l0) * 1000.0
    abs_max = float(np.abs(dl).max()) if len(dl) else 0.0
    abs_p99 = float(np.percentile(np.abs(dl), 99.0)) if len(dl) else 0.0
    n_big = int((np.abs(dl) > 5.0).sum())
    ok = l0 >= min_len
    s = l1[ok] / l0[ok] - 1.0
    if not len(s):
        return 0.0, 0.0, abs_max, abs_p99, n_big
    return float(np.percentile(s, pct)), float(s.max()), abs_max, abs_p99, n_big


def disp_stats(V: np.ndarray, rest: np.ndarray):
    d = np.linalg.norm(V - rest, axis=1)
    return float(d.max()), float(np.percentile(d, 95)), float(d.mean())
