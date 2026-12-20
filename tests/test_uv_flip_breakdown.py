# -*- coding: utf-8 -*-
"""test_uv_flip_breakdown.py — 翻转指标拆分：整岛镜像 vs 岛内局部折叠。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_semantic_core as sc


def _quad():
    # 两个共边三角组成一个 chart（平面 3D 绕序一致）
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
    F = np.array([[0, 1, 2], [1, 3, 2]], int)
    return V, F


def t_positive_chart_no_flips():
    V, F = _quad()
    UV = np.array([[[0, 0], [1, 0], [0, 1]], [[1, 0], [1, 1], [0, 1]]], float)
    r = sc.flip_breakdown(V, F, UV)
    assert r["raw_flipped_faces"] == 0 and r["local_fold_faces"] == 0 and r["mirror_faces"] == 0


def t_whole_island_mirror_counted_as_mirror_not_local():
    V, F = _quad()
    UV = np.array([[[0, 0], [1, 0], [0, 1]], [[1, 0], [1, 1], [0, 1]]], float)
    UV[..., 0] = 1.0 - UV[..., 0]  # 整 chart 水平镜像（整岛 UV 绕序反向）
    r = sc.flip_breakdown(V, F, UV)
    assert r["raw_flipped_faces"] == 2
    assert r["canonical_flipped_faces"] == 2
    assert r["mirror_faces"] == 2, "整岛镜像应计入 mirror_faces"
    assert r["local_fold_faces"] == 0, "整岛镜像不应计入局部折叠"


def t_single_folded_face_in_chart_counted_as_local_fold():
    V, F = _quad()
    UV = np.array([[[0, 0], [1, 0], [0, 1]], [[1, 0], [1, 1], [0, 1]]], float)
    # 保持共享边(1,2) UV 不变，把面1的顶点3翻到边另一侧 -> 面1局部翻折
    UV[1, 1] = [-0.2, 1.0]
    r = sc.flip_breakdown(V, F, UV)
    assert r["raw_flipped_faces"] == 1
    assert r["local_fold_faces"] == 1, "同 chart 混合符号应计入局部折叠"
    assert r["mirror_faces"] == 0


def t_nonfinite_uv_does_not_poison_area_fraction():
    V, F = _quad()
    UV = np.array([[[0, 0], [1, 0], [0, 1]], [[1, 0], [1, 1], [0, 1]]], float)
    UV[1, 1] = np.nan   # 未覆盖角点（transfer_surface 用 NaN 标记）
    r = sc.flip_breakdown(V, F, UV)
    assert np.isfinite(r["local_fold_area_frac"]) and np.isfinite(r["mirror_area_frac"])
    assert r["raw_flipped_faces"] == 0 and r["local_fold_faces"] == 0


def main():
    t_positive_chart_no_flips(); print("PASS t_positive_chart_no_flips")
    t_whole_island_mirror_counted_as_mirror_not_local(); print("PASS t_whole_island_mirror_counted_as_mirror_not_local")
    t_single_folded_face_in_chart_counted_as_local_fold(); print("PASS t_single_folded_face_in_chart_counted_as_local_fold")
    t_nonfinite_uv_does_not_poison_area_fraction(); print("PASS t_nonfinite_uv_does_not_poison_area_fraction")
    print("4/4 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
