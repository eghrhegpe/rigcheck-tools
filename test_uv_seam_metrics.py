# -*- coding: utf-8 -*-
"""test_uv_seam_metrics.py — 缝/UV 读数的最小钉桩（纯 numpy，不依赖 Blender/外部资产）

三根桩：
  1) UV 等比连续 → 1 片、0 缝、畸变 1.00；
  2) 共享边两侧用不同 vt → 2 片、1 条 10mm 内部缝；
  3) xatlas 式复制顶点（几何重合、拓扑断开）→ 焊回位置后仍要量到那条 10mm 缝。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import uv_seam_metrics as m

# 几何：两个并排正方形（各两三角），共享中间一条边（长度 10mm）
P6 = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [0, 1, 0], [1, 1, 0], [2, 1, 0]], float) * 10
F6 = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4]], int)


def t_no_seam_single_chart():
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1]], float)
    res, _root, _d = m.measure(P6, F6, UVp, F6.copy())
    assert res["charts"] == 1, "UV 连续应读 1 片，实读 %d" % res["charts"]
    assert res["seam_len_mm"] == 0.0, "没有缝，缝长应为 0，实读 %.3f" % res["seam_len_mm"]
    assert abs(res["dist_p95"] - 1.0) < 1e-6, "等比摊平畸变应为 1.00"


def t_split_uv_makes_seam():
    # 左半用 vt 0/1/4/3，右半用 vt 6/7/8/9（坐标整体右移 1）→ 中间边两侧 UV 不等
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1],
                    [1.5, 0], [2.5, 0], [2.5, 1], [1.5, 1]], float)
    UV = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 9]], int)
    res, _root, _d = m.measure(P6, F6, UVp, UV)
    assert res["charts"] == 2, "UV 断开应读 2 片，实读 %d" % res["charts"]
    assert abs(res["seam_len_mm"] - 10.0) < 1e-6, "缝长应是共享边 10mm，实读 %.3f" % res["seam_len_mm"]


def t_duplicate_vertices_are_welded():
    # 右半边换成复制顶点 6/7/8（与 1/2/5 同位置），中间那条边的两端仍分开
    P = np.vstack([P6, P6[1], P6[2], P6[5]])
    F = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 4]], int)
    UVp = np.array([[0, 0], [0.5, 0], [1, 0], [0, 1], [0.5, 1], [1, 1],
                    [1.5, 0], [2.5, 0], [2.5, 1], [1.5, 1]], float)
    UV = np.array([[0, 1, 4], [0, 4, 3], [6, 7, 8], [6, 8, 9]], int)
    res, _root, _d = m.measure(P, F, UVp, UV)
    assert res["charts"] == 2, "复制顶点后仍应读 2 片，实读 %d" % res["charts"]
    assert abs(res["seam_len_mm"] - 10.0) < 1e-6, "缝长应焊回 10mm，实读 %.3f" % res["seam_len_mm"]


def main():
    for fn in (t_no_seam_single_chart, t_split_uv_makes_seam, t_duplicate_vertices_are_welded):
        fn()
        print("PASS %s" % fn.__name__)
    print("3/3 PASS")


if __name__ == "__main__":
    main()
