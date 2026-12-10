# -*- coding: utf-8 -*-
"""hand_views 纯函数单测（不需要 bpy）。相机方位与分区计数是判读的地基，先钉住。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import hand_views as hv


def t_plane_normal():
    """一张躺在 XY 平面上的方片，PCA 最小特征向量应当是 ±Z。"""
    g = np.linspace(-0.05, 0.05, 11)
    V = np.array([[x, y, 0.0] for x in g for y in g])
    c, n = hv.part_matrix(V)
    assert abs(abs(n[2]) - 1.0) < 1e-6, n
    assert abs(n[0]) < 1e-6 and abs(n[1]) < 1e-6, n
    assert np.allclose(c, [0, 0, 0], atol=1e-9)


def t_tilted_normal():
    """整块绕 X 转 30°，法线要跟着转，不能还报 (0,0,1)。"""
    g = np.linspace(-0.05, 0.05, 11)
    V0 = np.array([[x, y, 0.0] for x in g for y in g])
    a = np.deg2rad(30)
    R = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    c, n = hv.part_matrix(V0 @ R.T)
    # PCA 特征向量符号不定，比较方向即可
    assert abs(abs(np.dot(n, R @ np.array([0, 0, 1.0]))) - 1.0) < 1e-6, n


def t_azimuths_unit_and_count():
    n = np.array([0.0, 0.0, 1.0])
    ds = hv.azimuths(n, np.array([1.0, 0.0, 0.0]), 8)
    assert len(ds) == 8
    for d in ds:
        assert abs(np.linalg.norm(d) - 1.0) < 1e-9


def t_azimuths_bias_along_normal():
    """每个方向都带 0.75n 分量 → 都在法线同一侧，不会拍到背面（背面拍出来是镜像，容易数错）。"""
    n = np.array([0.0, 0.0, 1.0])
    ds = hv.azimuths(n, np.array([1.0, 0.0, 0.0]), 8)
    for d in ds:
        assert np.dot(d, n) > 0.3, d


def t_azimuths_spread():
    """环拍要真散开：8 个方向里至少有一对夹角 > 60°。"""
    n = np.array([0.0, 0.0, 1.0])
    ds = hv.azimuths(n, np.array([1.0, 0.0, 0.0]), 8)
    ang = []
    for i in range(8):
        for j in range(i + 1, 8):
            ang.append(np.rad2deg(np.arccos(min(1.0, float(np.dot(ds[i], ds[j]))))))
    assert max(ang) > 60.0, max(ang)


def t_azimuths_degenerate_base():
    """base 与法线平行（arm_dir 正对掌心）时不能炸出 NaN。"""
    n = np.array([0.0, 0.0, 1.0])
    ds = hv.azimuths(n, np.array([0.0, 0.0, 1.0]), 4)
    for d in ds:
        assert np.all(np.isfinite(d)), d


def t_counts():
    own = np.array([0, 0, 1, 1, 2, 0, 1, 2, 2])
    hand = np.array([True] * 9)
    assert hv.counts_from_partition(own, hand, [0, 1, 2]) == [3, 3, 3]
    hand2 = np.array([True, False, True, False, True, True, False, True, True])
    assert hv.counts_from_partition(own, hand2, [0, 1, 2]) == [2, 1, 3]


def t_counts_empty_region():
    """某个指尖拿不到顶点时要出 0，不能少一格导致后面的区号串位。"""
    own = np.array([0, 0, 2, 2])
    assert hv.counts_from_partition(own, np.array([True] * 4), [0, 1, 2]) == [2, 0, 2]


def main():
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("t_") and callable(fn):
            try:
                fn()
                print("PASS %s" % name)
            except AssertionError as e:
                fails += 1
                print("FAIL %s -> %r" % (name, e))
    print("%d/%d PASS" % (sum(1 for k, v in globals().items() if k.startswith("t_") and callable(v)) - fails,
                          sum(1 for k, v in globals().items() if k.startswith("t_") and callable(v))))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
