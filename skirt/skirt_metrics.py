"""skirt_metrics.py — 裙绑定的共用度量（骨局部系穿透 / 边长伸长 / 顶点位移 / 判词）

被 skirt_clearance_probe.py、skirt_verdict.py、skirt_strain_field.py 共用，避免多套实现漂移。
所有函数只吃 numpy 数组，不碰 bpy 状态（bpy 相关在调用侧取顶点后传入）。

口径（ADR-009 §二十.236）：判定只认**绝对 mm 对 gate**；相对应变在细分后必然虚高，只作分布参考。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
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
    """裙顶点陷进腿面多深（米）。两者须已在同一骨局部系。

    **DEPRECATED（ADR-009 二十.237）**：胶囊口径已被 BVH 体内射线证伪——
    rest 假阳 103 点/7.4mm（真值 0）、stride 假阳 685 点/46.7mm（真值 0）、
    deep_squat 低估 12.8×（2059→161）。**不要用于新判据**。
    替代：`skirt_verdict.pen_bvh_mm()` / `skirt_stress_pose.pen_bvh()`，
    语义由 `pen/pen_calib.py` 校准台钉死。保留本函数只为旧探针能跑，勿新增调用。
    """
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


def edge_delta_mm(rest: np.ndarray, V: np.ndarray, e: np.ndarray):
    """逐边长度变化（带符号，mm）与静置长度（米）。伸长/压缩同一口径。"""
    l0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
    l1 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
    return (l1 - l0) * 1000.0, l0


def stretch_stats(V: np.ndarray, rest: np.ndarray, e: np.ndarray, pct=99.0, min_len=0.008,
                  min_abs_len=0.002):
    """边长伸长：返回 (相对 p99, 相对 max, 绝对 max_mm, 绝对 p99_mm, >5mm 边数, 短边豁免)。

    min_len：短于该值的边不参与**相对**统计——粗网格上 4mm 的小边一动就是 +100%，
    但它对观感没有意义（这件裙子三角边长中位 8mm，p05 只有 3mm）。
    min_abs_len：短于该值的边不参与**参照口径**统计（对齐 3dneko cloth validator 的
    `l0 >= 0.002` 门限）；但主判据仍用全部边，豁免只作为报告项，避免假绿。
    第 6 项 = {"exempt_edges", "exempt_max_mm", "eff_max_mm"}，eff_max 才是豁免后读数。
    """
    dl, l0 = edge_delta_mm(rest, V, e)
    ad = np.abs(dl)
    abs_max = float(ad.max()) if len(ad) else 0.0
    abs_p99 = float(np.percentile(ad, 99.0)) if len(ad) else 0.0
    n_big = int((ad > 5.0).sum())
    ok_abs = l0 >= min_abs_len
    n_lt = int((~ok_abs).sum())
    max_lt = float(ad[~ok_abs].max()) if n_lt else 0.0
    eff_max = float(ad[ok_abs].max()) if ok_abs.any() else abs_max
    exempt = {"exempt_edges": n_lt, "exempt_max_mm": round(max_lt, 3),
              "eff_max_mm": round(eff_max, 3)}
    ok = l0 >= min_len
    if not ok.any():
        return 0.0, 0.0, abs_max, abs_p99, n_big, exempt
    s = dl[ok] / (l0[ok] * 1000.0)   # dl 是 mm、l0 是 m，先统一再除；等价 l1/l0 - 1
    return float(np.percentile(s, pct)), float(s.max()), abs_max, abs_p99, n_big, exempt


def disp_stats(V: np.ndarray, rest: np.ndarray):
    d = np.linalg.norm(V - rest, axis=1)
    return float(d.max()), float(np.percentile(d, 95)), float(d.mean())


def per_vertex_max(dl: np.ndarray, e: np.ndarray, n_vert: int) -> np.ndarray:
    """每顶点在边集上的最大 |边长变化|（mm），用于空间染色。"""
    v = np.zeros(n_vert)
    d = np.abs(dl)
    for i in range(len(e)):
        a, b = int(e[i, 0]), int(e[i, 1])
        if d[i] > v[a]:
            v[a] = d[i]
        if d[i] > v[b]:
            v[b] = d[i]
    return v


def verdict_of(max_mm: float, over_gate: int, n_edges: int, gate: float,
               warn_ratio: float = 1.5, over_frac: float = 0.005) -> str:
    """单一判据（ADR-009 §二十.236）：绝对 max 对 gate，超 gate 边占比只用于收 WARN。

    PASS  max <= gate
    WARN  gate < max <= warn_ratio*gate 且 超 gate 边 <= over_frac*边集
    FAIL  其余
    """
    if max_mm <= gate:
        return "PASS"
    if max_mm <= warn_ratio * gate and over_gate <= max(1, int(over_frac * n_edges)):
        return "WARN"
    return "FAIL"
