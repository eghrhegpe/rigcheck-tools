# -*- coding: utf-8 -*-
"""tools/viewer/edge_metrics.py — 「哪条边被拉长了」的纯计算层（不 import bpy，可在系统 python 里测）

出图工具（shots_compare.py）与判词（台账）都得用同一把尺子，所以把尺子单独拆出来：
输入两态（静息 / 摆姿）的**世界坐标顶点表**与边表，输出每条边的长度增量，
并按 gate / 2×gate 分三档。

口径与 probe_deform 逐字对齐：`d = abs(posed - rest) × 1000`（**压缩也算超线**，
不只拉长），同一把尺子量同一件事，图上红橙条数才能和 deform.json 的 gt_edge 对上。

为什么按「增量」而不是「比例」：本资产裙腰静息边长 24.0/26.7mm，拉伸 22.2mm 是 91%；
但袖口短边 4mm 拉 2mm 也是 50%。比例会骗人，绝对毫米才是 bindgate 的判据口径（gate=9mm）。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

GATE_MM = 9.0          # bindgate 默认闸
RED_MM = 18.0          # 2×gate：尖峰档


def classify(diff_mm, gate_mm=GATE_MM, red_mm=RED_MM):
    """单条边的档位：ok / orange / red。"""
    if diff_mm > red_mm:
        return "red"
    if diff_mm > gate_mm:
        return "orange"
    return "ok"


def edge_rows(rest, pose, edges, obj_name, max_rows=None):
    """逐边算长度增量 → [(obj, a, b, rest_mm, pose_mm, diff_mm), ...]，按 diff 降序。"""
    rows = []
    n = min(len(rest), len(pose))
    for a, b in edges:
        if a >= n or b >= n:
            continue
        r = _dist(rest[a], rest[b]) * 1000.0
        p = _dist(pose[a], pose[b]) * 1000.0
        rows.append((obj_name, a, b, r, p, abs(p - r)))
    rows.sort(key=lambda x: -x[5])
    return rows[:max_rows] if max_rows else rows


def _dist(u, v):
    return ((u[0] - v[0]) ** 2 + (u[1] - v[1]) ** 2 + (u[2] - v[2]) ** 2) ** 0.5


def summarize(rows, gate_mm=GATE_MM, red_mm=RED_MM):
    """一组边的汇总：各档条数、最大增量及其归属件。"""
    red = [r for r in rows if classify(r[5], gate_mm, red_mm) == "red"]
    org = [r for r in rows if classify(r[5], gate_mm, red_mm) == "orange"]
    worst = rows[0] if rows else None
    out = {"red": len(red), "orange": len(org), "total": len(rows),
           "max_mm": round(worst[5], 2) if worst else 0.0,
           "max_obj": worst[0] if worst else "",
           "max_rest_mm": round(worst[3], 1) if worst else 0.0,
           "max_pose_mm": round(worst[4], 1) if worst else 0.0,
           "gate_mm": gate_mm, "red_mm": red_mm}
    return out


def caption(summary, state_label, extra=""):
    """给图配一行判词（图和数字必须成对出现，避免「看图猜」。）"""
    s = "%s：红线 %d / 橙 %d，max %.1fmm" % (
        state_label, summary["red"], summary["orange"], summary["max_mm"])
    if summary["max_obj"]:
        s += "（%s，静息 %.1f→%.1f）" % (
            summary["max_obj"], summary["max_rest_mm"], summary["max_pose_mm"])
    if extra:
        s += extra
    return s


def barycenter(points):
    if not points:
        return (0.0, 0.0, 0.0)
    n = float(len(points))
    return (sum(p[0] for p in points) / n,
            sum(p[1] for p in points) / n,
            sum(p[2] for p in points) / n)
