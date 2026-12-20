# -*- coding: utf-8 -*-
"""test_uv_transfer_surface.py — 高模表面 → 低模角点 UV 迁移的最小钉桩（纯 numpy + trimesh）。

三根桩：
  1) 平面高模 + 同顶点粗低模：迁移后低模角点 UV 应复现平面 UV（xy），误差 < 1e-5；
  2) 跨 chart 面：低模面三个角点落到高模两个不同 chart 上，应被标记为跨缝面；
  3) 越界 / 远离表面的角点：最近距离超阈值应标记 uncovered，不臆造 UV。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from uv import uv_transfer_surface as ts


def _plane_high():
    # 2x2 网格，z=0；顶点坐标 (x, y)，平面 UV = (x, y)
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0],
                  [0, 2, 0], [1, 2, 0], [2, 2, 0]], float)
    F = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4],
                  [3, 4, 7], [3, 7, 6], [4, 5, 8], [4, 8, 7]], int)
    UVv = V[:, :2].copy()  # 顶点平面 UV = xy
    UV = UVv[F]            # 逐角点 UV (nf, 3, 2)
    return V, F, UV, UVv


def t_transfer_recovers_planar_uv():
    V, F, UV, UVv = _plane_high()
    # 同拓扑平面：面级对应应逐面复现高模角点 UV
    Fl = F
    out = ts.transfer_surface(V, F, UV, V, Fl, max_dist=1e-3)
    low_uv = out["low_uvc"]
    expect = UVv[Fl]
    got = low_uv[np.arange(len(Fl))]
    err = float(np.abs(got - expect).max())
    assert err < 1e-5, "迁移 UV 与平面 UV 最大误差 %.2e" % err
    assert not out["uncovered"].any(), "本件低模顶点都在高模表面，不应有 uncovered"


def t_cross_chart_face_flagged():
    # 高模：两个分开的三角，UV 分属两个不相交区间（chart A ∈ [0,0.3]，chart B ∈ [0.7,1]）
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                  [2, 0, 0], [3, 0, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 2], [3, 4, 5]], int)
    UVv = np.array([[0.0, 0.0], [0.3, 0.0], [0.0, 0.3],
                    [0.7, 0.7], [1.0, 0.7], [0.7, 1.0]], float)
    UV = UVv[F]  # 逐角点 UV (nf, 3, 2)
    # 低模一个三角跨在两高模三角之间（顶点取两三角邻近位置）
    Vl = np.array([[0.5, 0.2, 0.0], [2.5, 0.2, 0.0], [1.0, 0.8, 0.0]], float)
    Fl = np.array([[0, 1, 2]], int)
    out = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0)
    assert out["cross_chart_faces"].tolist() == [True], "跨两 chart 的面应标记跨缝"
    assert np.all((out["low_uvc"] >= 0) & (out["low_uvc"] <= 1))


def t_uncovered_flagged_when_off_surface():
    V, F, UV, _ = _plane_high()
    # 退化三角：角点 0 远离表面，角点 1 在表面上
    Vl = np.array([[10.0, 10.0, 10.0], [1.0, 1.0, 0.0]], float)
    Fl = np.array([[0, 1, 1]], int)
    out = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1e-3)
    assert out["uncovered"][0, 0], "远离表面的角点应标记 uncovered"
    assert np.isnan(out["low_uvc"][0, 0]).all(), "uncovered 角点 UV 应为 NaN，不得臆造"


def main():
    t_transfer_recovers_planar_uv()
    print("PASS t_transfer_recovers_planar_uv")
    t_cross_chart_face_flagged()
    print("PASS t_cross_chart_face_flagged")
    t_uncovered_flagged_when_off_surface()
    print("PASS t_uncovered_flagged_when_off_surface")
    print("3/3 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
