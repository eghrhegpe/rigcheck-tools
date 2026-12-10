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
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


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


def tube(rings=11, seg=24, h=550.0, r=90.0, lean=260.0):
    """躯干近似：一圈圈环，整体沿 y 倾斜（z 中心随高度漂移）——用来验「前后按本段 z 中位分」"""
    P, F = [], []
    for j in range(rings):
        y = j * h / (rings - 1)
        cz = lean * (1.0 - y / h)          # 底段靠前、顶段靠后
        for i in range(seg):
            a = 2 * np.pi * i / seg
            P.append([r * np.cos(a), y, cz + r * np.sin(a)])
    for j in range(rings - 1):
        for i in range(seg):
            a = j * seg + i
            b = j * seg + (i + 1) % seg
            F.append([a, b, a + seg])
            F.append([b, b + seg, a + seg])
    return np.array(P, float), np.array(F, int)


def t_body_bands_use_own_z_median():
    P, F = tube()
    mv = np.arange(len(P))
    lab, geo = Z.label_body(P, F, mv)
    assert lab.min() >= 0, "躯干存在未分区顶点（-1）"
    assert geo["height_mm"] == 550.0, "量到高度 %.1f" % geo["height_mm"]
    names = Z.BODY_ZONES
    # 领口只占顶段，且必须是单区（不分前后）
    top = P[:, 1] > 550 * 0.88
    assert set(lab[top]) <= {0}, "领口段混进了前后区：%s" % sorted(set(lab[top]))
    assert (lab[P[:, 1] < 550 * 0.15] >= 7).all(), "下缘段没落到下缘两区"
    # 逐段核：本段 z 大于本段中位的顶点必须判「前」。
    # band 0..4 = 下缘|髋|腹|胸|领口，对应前区 7|5|3|1|0（顺序与 label_body 里的一致）
    edges = [0.20, 0.45, 0.62, 0.87]
    t = (P[:, 1] - 0.0) / 550.0
    band = np.digitize(t, edges)
    front_of = {0: 7, 1: 5, 2: 3, 3: 1}
    for b, front in front_of.items():
        m = band == b
        if not m.any():
            continue
        zmed = np.median(P[m, 2])
        up = m & (P[:, 2] > zmed)
        assert (lab[up] == front).all(), "band %d 前排（z>本段中位）没判成前区 %d" % (b, front)
    # 反证：换成全身 z 中位，同一个 tube 上会判反一批顶点（倾斜躯干，顶段整体在 z 小侧）
    zm_all = np.median(P[:, 2])
    global_front = P[:, 2] > zm_all
    band_front = np.isin(lab, [1, 3, 5, 7])
    wrong = int((global_front != band_front).sum())
    assert wrong > 0, "反证失败：全身中位与逐段中位没分歧，这根桩没测到东西"
    print("   全身中位会判反 %d/%d 顶点（约 %.0f pct），逐段中位判对"
          % (wrong, len(P), 100.0 * wrong / len(P)))


def t_zone_stats_shared_path():
    """共用记账：缝全落在一个小区、面积却在大区 —— enrich 必须 >1，且总量对得上"""
    P, F, _b = grid_plate(n=7)
    F = F
    # 边表（去重）+ 全 seam、全可见
    E = set()
    for f in F:
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            E.add((min(int(a), int(b)), max(int(a), int(b))))
    E = np.array(sorted(E), int)
    # 缝只走在窄条里（窄条面积小、缝多）——模拟「缝挤在一小块上」
    cut = 60.0     # 落在 x=80 与 x=120 两列之间：面按多数顶点归属才不会两边都算不到
    seam = (P[E[:, 0], 0] > cut) & (P[E[:, 1], 0] > cut)   # 两端都在窄条里才算窄条的缝
    vis = np.ones(len(F), bool)
    # 右半竖条判成 1 区（面积小），其余 0 区
    lab = (P[:, 0] > cut).astype(int)
    rows, tot = Z.zone_stats(P, F, E, seam, vis, lab, ["全区", "窄条"])
    d = {r["zone"]: r for r in rows}
    L = float(np.linalg.norm(P[E[seam, 0]] - P[E[seam, 1]], axis=1).sum())
    assert abs(tot["seam_mm"] - L) < 1e-6, "总缝长 " + repr(tot["seam_mm"]) + " ≠ 边表长 " + repr(L)
    assert abs(sum(r["all_mm"] for r in rows) - L) < 0.2, "分区加起来不等于总缝长"
    assert d["窄条"]["enrich"] > 1.0, "窄条面积小、缝全在它上面，enrich 应 >1，实读 " + repr(d["窄条"]["enrich"])
    assert d["全区"]["all_mm"] == 0.0, "大区不该吃缝，实读 " + repr(d["全区"]["all_mm"])
    assert abs(sum(r["vis_area_pct"] for r in rows) - 100.0) < 0.11, "可见面积占比不合计 100%"


def main():
    for fn in (t_main_component_drops_shard, t_anchor_picks_frontmost,
               t_body_bands_use_own_z_median, t_zone_stats_shared_path):
        fn()
        print("PASS %s" % fn.__name__)
    print("4/4 PASS")


if __name__ == "__main__":
    main()
    raise SystemExit(emit_rc(0))
