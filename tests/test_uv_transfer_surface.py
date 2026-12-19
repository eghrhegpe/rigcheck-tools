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



def t_weld_merges_same_chart_corners():
    # 两个共享边(1-2)的三角，同 chart；共享顶点 UV 初值不一致 → 咬合后应相等
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [1, 0], [0, 1]]
    UVc[1] = [[1.2, 0.2], [1, 1], [0.2, 1.2]]  # 顶点1/2 与面0不一致
    out = ts.weld_corner_uvs(V, F, UVc, np.array([7, 7]))
    uv = out["uv"]
    # 共享顶点 1：面0角1 与 面1角0 相等；顶点 2：面0角2 与 面1角2 相等
    assert np.allclose(uv[0, 1], uv[1, 0], atol=1e-12)
    assert np.allclose(uv[0, 2], uv[1, 2], atol=1e-12)
    assert out["changed_corners"] >= 2
    # 非共享角点(0,0)与(3,3)不动
    assert np.allclose(uv[0, 0], [0, 0]) and np.allclose(uv[1, 1], [1, 1])


def t_weld_keeps_cross_chart_separate():
    # 同一对三角但种子 chart 不同（跨源缝）→ 共享顶点 UV 不合并
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [0.2, 0], [0, 0.2]]
    UVc[1] = [[0.8, 0.8], [1, 1], [0.8, 1]]
    out = ts.weld_corner_uvs(V, F, UVc, np.array([1, 2]))
    uv = out["uv"]
    assert np.allclose(uv, UVc), "跨 chart 共享顶点不得被焊接"
    assert out["changed_corners"] == 0


def t_weld_area_weighted_and_uncovered_untouched():
    # 面0 面积 1、面1 面积 1；共享顶点1 的 UV 均值 = (0.5,0.5)
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    UVc = np.zeros((2, 3, 2))
    UVc[0] = [[0, 0], [0, 0], [0, 1]]
    UVc[1] = [[1, 1], [1, 1], [0, 1]]
    unc = np.zeros((2, 3), bool)
    unc[1, 0] = True  # 面1角0 uncovered，不参与合并也不回写
    out = ts.weld_corner_uvs(V, F, UVc, np.array([3, 3]), uncovered=unc)
    uv = out["uv"]
    assert np.isclose(uv[0, 1, 0], 0.0) and np.isclose(uv[0, 1, 1], 0.0)
    assert np.allclose(uv[1, 0], [1, 1]), "uncovered 角点不应被改写"


def main():
    t_transfer_recovers_planar_uv()
    print("PASS t_transfer_recovers_planar_uv")
    t_cross_chart_face_flagged()
    print("PASS t_cross_chart_face_flagged")
    t_uncovered_flagged_when_off_surface()
    print("PASS t_uncovered_flagged_when_off_surface")
    t_weld_merges_same_chart_corners()
    print("PASS t_weld_merges_same_chart_corners")
    t_weld_keeps_cross_chart_separate()
    print("PASS t_weld_keeps_cross_chart_separate")
    t_weld_area_weighted_and_uncovered_untouched()
    print("PASS t_weld_area_weighted_and_uncovered_untouched")
    print("6/6 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
