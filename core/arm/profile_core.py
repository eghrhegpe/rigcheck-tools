# -*- coding: utf-8 -*-
"""core/arm/profile_core.py — 手臂剖面测量纯函数核心（§二十.156）。

从 `scripts/arm_profile_obj.py` 拆出：OBJ 顶点读入、沿手臂轴切片剖面、
横截面半径局部极小（肘/腕）检出与上臂:前臂:手比例计算。不含 CLI 与出图。
"""
from __future__ import annotations

import math


def load_vertices(path):
    """读 OBJ 的 `v x y z` 行（忽略 vn/vt/f/注释）。"""
    V = []
    with open(path, errors="ignore", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("v "):
                a = line.split()
                V.append((float(a[1]), float(a[2]), float(a[3])))
    return V


def profile(V, side="R", bin_mm=2.0):
    """沿侧向轴分箱，返回 [{x, radial, n}]、身高 H、最外侧 amax。

    坐标约定：Tripo 导出 forward_axis=Z → 横向=z、向上=y、前后=x。
    side="R" 取 +z；side="L" 取 -z。只保留手臂轴高度 ±0.06H 且 |横向|≥0.10H 的点。
    """
    ys = [v[1] for v in V]
    y0, H = min(ys), max(ys) - min(ys)
    lat = [v[2] for v in V]
    lx = lat if side == "R" else [-z for z in lat]
    amax = max(lx)
    # 肩部起算点：从体侧外扩，取 0.10H 作为躯干边界
    x0 = 0.10 * H
    # 先定手臂轴高度：取最外侧 5% 顶点的中位高度，再只保留轴附近 ±0.06H 的顶点，
    # 否则裙摆/发梢会被算进横截面，半径虚高（首测 197.9mm 就是这个原因）。
    far = sorted(((x, v[1]) for v, x in zip(V, lx) if x > 0.30 * H), key=lambda t: -t[0])[:max(50, len(V) // 40)]
    arm_y = sorted(y for _, y in far)[len(far) // 2] if far else 0.75 * H
    bins = {}
    for v, x in zip(V, lx):
        if x < x0 or abs(v[1] - arm_y) > 0.06 * H:
            continue
        k = int((x - x0) / (bin_mm / 1000.0))
        bins.setdefault(k, []).append((v[0], v[1] - y0, v[2]))
    rows = []
    for k in sorted(bins):
        pts = bins[k]
        if len(pts) < 6:
            continue
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        rad = max(math.hypot(p[0] - cx, p[1] - cy) for p in pts)
        rows.append(dict(x=x0 + (k + 0.5) * bin_mm / 1000.0, radial=rad, n=len(pts)))
    return rows, H, amax


def minima(rows, win=8):
    """局部极小：半径在 ±win 邻域内最小，且比两侧峰值低 >4mm；相邻极小（<0.02）合并。"""
    out = []
    for i in range(win, len(rows) - win):
        seg = rows[i - win:i + win + 1]
        if rows[i]["radial"] <= min(r["radial"] for r in seg) + 1e-9:
            l = max(r["radial"] for r in rows[i - win:i])
            r = max(r["radial"] for r in rows[i + 1:i + win + 1])
            depth = min(l, r) - rows[i]["radial"]
            if depth > 0.004:
                out.append((rows[i]["x"], rows[i]["radial"], depth))
    # 合并相邻
    merged = []
    for x, rad, d in out:
        if merged and abs(x - merged[-1][0]) < 0.02:
            if d > merged[-1][2]:
                merged[-1] = (x, rad, d)
        else:
            merged.append((x, rad, d))
    return merged


def segment_ratios(shoulder_x, elbow_x, wrist_x, amax):
    """三段长度与归一比例，及对医学参考 17.5:15.2:10.8 的百分比偏差。"""
    ua = elbow_x - shoulder_x
    fa = wrist_x - elbow_x
    hd = amax - wrist_x
    tot = ua + fa + hd
    medical = (0.401, 0.348, 0.247)
    if abs(tot) < 1e-12:
        frac = (0.0, 0.0, 0.0)
        dev_pct = (0.0, 0.0, 0.0)
    else:
        frac = (ua / tot, fa / tot, hd / tot)
        dev_pct = tuple((frac[i] / medical[i] - 1.0) * 100.0 for i in range(3))
    return dict(shoulder_x=shoulder_x, elbow_x=elbow_x, wrist_x=wrist_x,
                ua=ua, fa=fa, hd=hd, tot=tot,
                frac=frac, medical=medical, dev_pct=dev_pct)