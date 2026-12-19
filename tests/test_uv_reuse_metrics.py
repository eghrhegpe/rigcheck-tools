# -*- coding: utf-8 -*-
"""test_uv_reuse_metrics.py — 原贴图复用率 / 接缝破坏率读数钉桩（纯 numpy + trimesh）。

桩：
  1) 高低同拓扑、UV 一致 → 面复用率 1.0，texel 有效命中高；
  2) 低模 UV 整体平移 0.3 → 一致面接近 0；
  3) 双 chart 平面：中间一条源缝在粗低模上仍应判为保留缝。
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
    # 两个 chart：左半 UV ∈ [0,0.5]，右半 UV ∈ [0.5,1]，中间一条源缝
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0],
                  [0, 1, 0], [1, 1, 0], [2, 1, 0]], float)
    F = np.array([[0, 1, 4], [1, 2, 5], [3, 4, 1], [4, 5, 2]], int)
    UV = np.array([[[0.0, 0.0], [0.5, 0.0], [0.5, 0.5]],
                   [[0.5, 0.0], [1.0, 0.0], [1.0, 0.5]],
                   [[0.0, 1.0], [0.5, 1.0], [0.5, 0.5]],
                   [[0.5, 1.0], [1.0, 1.0], [1.0, 0.5]]], float)
    rep = rm.seam_breakage(V, F, UV, V, F, UV, uv_thresh=1e-4)
    assert rep["source_seams"] >= 1
    assert rep["preserved_frac"] > 0.5
    assert rep["destroyed_frac"] < 0.5


def main():
    t_reuse_full_when_identical()
    print("PASS t_reuse_full_when_identical")
    t_reuse_near_zero_when_shifted()
    print("PASS t_reuse_near_zero_when_shifted")
    t_seam_preserved_on_coarse_mesh()
    print("PASS t_seam_preserved_on_coarse_mesh")
    print("3/3 PASS")


if __name__ == "__main__":
    main()
