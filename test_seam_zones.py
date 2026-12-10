# -*- coding: utf-8 -*-
"""test_seam_zones.py — 分区工具的两根桩（纯 numpy）

1) 主壳判定：多挂一片离体发饰，分区只在主壳上做（发饰不参与锚点搜索，也不吃缝）；
2) 锚点贴「朝前最外面」：一块带前凸的板，鼻锚点必须取凸点（z 最大），不是板面。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import seam_zones as Z


def grid_plate(n=9, size=240.0):
    """n×n 顶点的方板（x,y ∈ [-size/2, size/2]，z=0），中间一行中间一点前凸 20mm"""
    xs = np.linspace(-size / 2, size / 2, n)
    P = np.array([[x, y, 0.0] for y in xs for x in xs], float)
    F = []
    for j in range(n - 1):
        for i in range(n - 1):
            a = j * n + i
            F.append([a, a + 1, a + n])
            F.append([a + 1, a + n + 1, a + n])
    # 凸点放在「鼻锚点该找的位置」：x=0，y = 板底 + 0.36×板高
    chin, H = P[:, 1].min(), P[:, 1].max() - P[:, 1].min()
    ty = chin + 0.36 * H
    c = int(np.argmin(np.abs(P[:, 0]) + np.abs(P[:, 1] - ty) * 4))
    P[c, 2] = 20.0
    return P, np.array(F, int), c


P, F, BUMP = grid_plate()
SHARD = np.array([[600, 0, 0], [620, 0, 0], [600, 20, 0]], float)
P_all = np.vstack([P, SHARD])
F_all = np.vstack([F, [[len(P), len(P) + 1, len(P) + 2]]])


def t_main_component_drops_shard():
    Fm, mv, nkeep, nall = Z._main_component(P_all, F_all)
    assert nkeep == len(F) and nall == len(F) + 1, "主壳面数 %d / 总 %d" % (nkeep, nall)
    assert max(mv) < len(P), "发饰顶点不该进主壳，实读最大 id %d" % max(mv)


def t_anchor_picks_frontmost():
    Fm, mv, _nk, _na = Z._main_component(P_all, F_all)
    lab, geo = Z.label_vertices(P_all, Fm, mv)
    picked = geo["seeds"]["鼻"]
    assert int(BUMP) in picked, "鼻锚点应取前凸点 %d，实读 %s" % (BUMP, picked)
    assert len(lab) == len(P_all)
    # 缝在板上任何地方都必须被分到某个区，不能留 -1
    assert lab[mv].min() >= 0, "主壳顶点存在未分区（-1）"


def main():
    for fn in (t_main_component_drops_shard, t_anchor_picks_frontmost):
        fn()
        print("PASS %s" % fn.__name__)
    print("2/2 PASS")


if __name__ == "__main__":
    main()
    sys.exit(0)
