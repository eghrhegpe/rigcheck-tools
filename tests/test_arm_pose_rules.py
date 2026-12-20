# -*- coding: utf-8 -*-
"""arm_pose_rules 纯函数单测：手臂轴系识别、躯干保护区、拉伸/位移度量。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.arm import pose_rules as pr


def t_axes_layout_picks_height_then_widest_remaining():
    # 高(z)=1.0, 宽(x)=0.4, 厚(y)=0.2 → up=z, lat=x, dep=y
    P0 = np.array([[0.0, 0.0, 0.0], [0.4, 0.2, 1.0]])
    lay = pr.axes_layout(P0)
    assert lay["up"] == 2 and lay["lat"] == 0 and lay["dep"] == 1
    assert np.isclose(lay["H"], 1.0) and np.isclose(lay["lo"], 0.0)
    assert np.isclose(lay["clat"], 0.2)
    # 高(z)不变，x 跨度 0.1，y 跨度 0.5 → lat=y
    P1 = np.array([[0.0, 0.0, 0.0], [0.1, 0.5, 1.0]])
    lay1 = pr.axes_layout(P1)
    assert lay1["lat"] == 1 and lay1["dep"] == 0 and np.isclose(lay1["clat"], 0.25)


def t_torso_mask_thresholds():
    # up=2, lat=0, H=1, lo=0, clat=0
    P = np.array([[0.00, 0.0, 0.50],    # v<0.62 → 保护区
                  [0.30, 0.0, 0.80],    # 低处/近中线都不满足 → 臂区
                  [0.01, 0.0, 0.90],    # dlat<0.055 → 保护区
                  [0.055, 0.0, 0.62],   # 两阈值「恰好不满足」→ 不在保护区
                  [0.00, 0.0, 0.625],   # v 刚过 0.62 但 dlat=0 → 保护区
                  [0.20, 0.0, 0.619]])  # v 刚低于 0.62 → 保护区
    m = pr.torso_mask(P, up=2, lat=0, H=1.0, lo=0.0, clat=0.0)
    assert m.tolist() == [True, False, True, False, True, True], m.tolist()


def _square():
    P0 = np.array([[0.0, 0.0, 0.0],
                   [1.0, 0.0, 0.0],
                   [0.0, 1.0, 0.0],
                   [1.0, 1.0, 0.0]], dtype=float)
    E = np.array([[0, 1], [1, 3], [0, 2], [2, 3]], dtype=int)
    torso = np.array([True, False, False, False])
    return P0, E, torso


def t_stretch_metrics_identity():
    P0, E, torso = _square()
    d = pr.stretch_metrics(P0, P0.copy(), E, torso)
    assert d["moved"] == 0 and d["max_disp_mm"] == 0.0
    assert d["torso_moved"] == 0 and d["torso_moved_1mm"] == 0
    assert d["stretch_p99"] == 1.0 and d["stretch_max"] == 1.0 and d["compress_min"] == 1.0


def t_stretch_metrics_detects_stretch_and_torso_guard():
    P0, E, torso = _square()
    cur = P0.copy()
    cur[1] += np.array([1.0, 0.0, 0.0])    # 右移 1：边 0-1 拉长 2×，边 1-3 变 √2
    d = pr.stretch_metrics(P0, cur, E, torso)
    assert d["moved"] == 1
    assert np.isclose(d["max_disp_mm"], 1000.0)
    assert d["torso_moved"] == 0 and d["torso_moved_1mm"] == 0, "非躯干顶点移动不计串扰"
    assert np.isclose(d["stretch_max"], 2.0)
    assert 1.9 < d["stretch_p99"] < 2.0, d["stretch_p99"]   # 4 条边 p99 线性插值 ≈1.98
    assert np.isclose(d["compress_min"], 1.0)
    # 躯干顶点移动 0.5mm：>1e-4 计入 moved，但不该算 >1mm 串扰
    cur0 = P0.copy()
    cur0[0] += np.array([0.0005, 0.0, 0.0])
    d0 = pr.stretch_metrics(P0, cur0, E, torso)
    assert d0["moved"] == 1 and d0["torso_moved"] == 1 and d0["torso_moved_1mm"] == 0
    # 躯干顶点移动 2mm：两项都计数
    cur1 = P0.copy()
    cur1[0] += np.array([0.002, 0.0, 0.0])
    d1 = pr.stretch_metrics(P0, cur1, E, torso)
    assert d1["torso_moved"] == 1 and d1["torso_moved_1mm"] == 1


def t_stretch_metrics_skips_zero_length_edges():
    P0 = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=float)
    cur = P0.copy()
    cur[2] += np.array([1.0, 0.0, 0.0])    # 唯一边 1-2 由 1 → 2
    E = np.array([[0, 1], [1, 2]], dtype=int)   # 0-1 是零长边，必须剔除
    d = pr.stretch_metrics(P0, cur, E, np.array([False, False, False]))
    assert np.isfinite(d["stretch_max"]) and np.isclose(d["stretch_max"], 2.0)
    assert np.isclose(d["stretch_p99"], 2.0)


def t_scripts_use_shared_core():
    root = HERE
    with open(os.path.join(root, "pose/pose_arm_pose_sweep.py"), encoding="utf-8") as _fh:
        src = _fh.read()
    assert "from core.arm import pose_rules as PR" in src
    assert "def metrics(" in src, "入口保留 metrics 包装供循环调用"
    assert "PR.stretch_metrics(" in src and "PR.axes_layout(" in src and "PR.torso_mask(" in src


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))