# -*- coding: utf-8 -*-
"""test_uv_reuse_metrics.py — 原贴图复用率 / 接缝破坏率读数钉桩（纯 numpy + trimesh）。

桩：
  1) 高低同拓扑、UV 一致 → 面复用率 1.0，texel 有效命中高；
  2) 低模 UV 整体平移 0.3 → 一致面接近 0；
  3) 双 chart 平面：中间一条源缝在粗低模上仍应判为保留缝；
  4) 低模两侧 UV 并成连续 → 源缝判破坏；
  5) 新图集（atlas_new）→ preserved/destroyed 为 N/A。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from uv import uv_reuse_metrics as rm


def _plane():
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0],
                  [0, 2, 0], [1, 2, 0], [2, 2, 0]], float)
    F = np.array([[0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4],
                  [3, 4, 7], [3, 7, 6], [4, 5, 8], [4, 8, 7]], int)
    UVv = V[:, :2] / 2.0
    UV = UVv[F]
    return V, F, UV, UVv


def _two_chart():
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 4], [1, 2, 5], [3, 4, 1], [4, 5, 2]], int)
    UV = np.array([[[0.0, 0.0], [0.5, 0.0], [0.5, 0.5]],
                   [[0.5, 0.0], [1.0, 0.0], [1.0, 0.5]],
                   [[0.0, 1.0], [0.5, 1.0], [0.5, 0.5]],
                   [[0.5, 1.0], [1.0, 1.0], [1.0, 0.5]]], float)
    return V, F, UV


def t_reuse_full_when_identical():
    V, F, UV, UVv = _plane()
    rep = rm.face_reuse(V, F, UV, V, F, UV, alpha_texel=1.0, res=512)
    assert rep["face_reuse_frac"] == 1.0, rep["face_reuse_frac"]
    assert rep["area_weighted_reuse"] == 1.0
    assert rep["uncovered"] == 0


def t_reuse_near_zero_when_shifted():
    V, F, UV, UVv = _plane()
    shifted = (UVv[F] + 0.3) % 1.0
    rep = rm.face_reuse(V, F, UV, V, F, shifted, alpha_texel=1.0, res=512)
    assert rep["face_reuse_frac"] < 0.05, rep["face_reuse_frac"]


def t_seam_preserved_on_coarse_mesh():
    V, F, UV = _two_chart()
    rep = rm.seam_breakage(V, F, UV, V, F, UV, uv_sep=0.02)
    assert rep["source_seams"] >= 1
    assert rep["preserved_frac"] > 0.5
    assert rep["destroyed_frac"] < 0.5


def t_seam_destroyed_when_continuous():
    V, F, UV = _two_chart()
    # 低模两侧都压到左半 chart 的连续 UV（缝被抹掉）
    flat = np.array([[[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]],
                     [[0.2, 0.1], [0.3, 0.1], [0.3, 0.2]],
                     [[0.1, 0.3], [0.2, 0.3], [0.2, 0.2]],
                     [[0.2, 0.3], [0.3, 0.3], [0.3, 0.2]]], float)
    rep = rm.seam_breakage(V, F, UV, V, F, flat, uv_sep=0.02)
    assert rep["destroyed"] >= 1, rep
    assert rep["preserved"] == 0


def t_seam_na_for_new_atlas():
    V, F, UV = _two_chart()
    rep = rm.seam_breakage(V, F, UV, V, F, UV, atlas_new=True)
    assert rep["preserved"] is None and rep["destroyed"] is None
    assert rep["added_frac"] is not None



def t_added_seam_uses_low_vertex_coords():
    """新增缝判定必须用低模自己的顶点坐标：低模仅重排顶点编号时，同几何同缝
    不应因为拿高模同号顶点坐标而误报新增缝（曾误用 Vh_w[a]/Vh_w[b]）。"""
    V, F, UV = _two_chart()
    # 低模同几何同拓扑但顶点重排：把低模 seam 端点 1,2,4,5 重排到别的编号
    perm = np.array([1, 4, 5, 2, 3, 0], int)
    inv = np.argsort(perm)
    Vl = V[perm]
    Fl = inv[F]
    # 原坐标 UV 按新顶点重排（保持与 _two_chart 相同的 chart 划分）
    UVv = np.zeros((len(V), 2))
    for f in range(len(F)):
        for k in range(3):
            UVv[F[f, k]] = UV[f, k]
    UVl = UVv[perm][Fl]
    rep_fixed = rm.seam_breakage(V, F, UV, Vl, Fl, UVl, uv_sep=0.02)
    assert rep_fixed["added_seams"] == 0, rep_fixed
    assert rep_fixed["preserved_frac"] > 0.5, rep_fixed


def main():
    t_reuse_full_when_identical()
    print("PASS t_reuse_full_when_identical")
    t_reuse_near_zero_when_shifted()
    print("PASS t_reuse_near_zero_when_shifted")
    t_seam_preserved_on_coarse_mesh()
    print("PASS t_seam_preserved_on_coarse_mesh")
    t_seam_destroyed_when_continuous()
    print("PASS t_seam_destroyed_when_continuous")
    t_seam_na_for_new_atlas()
    print("PASS t_seam_na_for_new_atlas")
    t_added_seam_uses_low_vertex_coords()
    print("PASS t_added_seam_uses_low_vertex_coords")
    print("6/6 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
