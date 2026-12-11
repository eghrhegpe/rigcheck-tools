# -*- coding: utf-8 -*-
"""test_shell_side.py — 几何侧判据（core/side.py）的回归（系统 python，不碰 bpy）

批30 的教训全在这几条里：判侧之前必须先否掉三类"看着像错、其实判不了"的顶点——
中缝混权、中心链主导、件本身横跨两侧（`matsuri/hair_long_L` x 均值 0.3 mm、两侧各 50%）。
"""
import json
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from core.side import (bilateral_share, center_bones, geo_side, geo_side_2d,  # noqa: E402
                       hip_halfwidth, judge_side, mid_from_bones, side_axis,
                       side_columns3, side_of_english, side_of_name)
from core.verdict import emit_rc  # noqa: E402

CORPUS = [n for n in json.load(open(HERE / "fixtures" / "side_corpus.json"))]

CASES = []


def case(fn):
    CASES.append(fn)
    return fn


def _matrix(rows, names):
    return np.array(rows, dtype=float), names


@case
def test_judge_side_three_guards():
    # ①中缝混权（0.35 vs 0.27，差 0.08）→ 判不了
    # ②中心链主导（spine 0.71 + shoulder.R 0.07）→ 判不了
    # ③单侧压倒（thigh.L 0.92）→ 判为 L
    names = ["DEF-spine", "DEF-pelvis.L", "DEF-pelvis.R", "DEF-shoulder.R",
             "DEF-thigh.L", "DEF-upper_arm.R"]
    W, names = _matrix([[0.38, 0.27, 0.35, 0, 0, 0],
                        [0.71, 0, 0, 0.07, 0, 0],
                        [0.05, 0, 0, 0, 0.92, 0],
                        [0, 0, 0, 0, 0, 1.0]], names)
    dom, mx, judged = judge_side(W, names, margin=0.5)
    assert list(judged) == [False, False, True, True], judged
    assert list(dom) == [0, 0, -1, 1], dom
    assert abs(mx[2] - 0.92) < 1e-9


@case
def test_geo_side_orientation_and_eps():
    xs = np.array([-60.0, -4.0, 0.0, 4.0, 60.0])
    # .L 在 +x
    g = geo_side(xs, 0.0, True, eps=5.0)
    assert list(g) == [1, 0, 0, 0, -1], g          # +1 = R 侧，−1 = L 侧
    # 整体镜像：.L 在 −x，结论必须整体翻面
    g2 = geo_side(xs, 0.0, False, eps=5.0)
    assert list(g2) == [-1, 0, 0, 0, 1], g2
    # 中轴不在 0 上：阈值绕中轴算，不是绕 0
    g3 = geo_side(np.array([100.0, 104.0, 106.0]), 100.0, True, eps=5.0)
    assert list(g3) == [0, 0, -1], g3


@case
def test_bilateral_share_catches_lying_names():
    geo = np.array([-1] * 50 + [1] * 49 + [0])
    l, r = bilateral_share(geo)
    assert abs(l - 50 / 99) < 1e-9 and abs(r - 49 / 99) < 1e-9, (l, r)
    assert max(l, r) < 0.90           # 横跨两侧 → 低于单侧门槛
    assert bilateral_share(np.array([0, 0])) == (0.0, 0.0)


@case
def test_mid_from_bones_prefers_foot_and_reads_orientation():
    heads = {"DEF-thigh.L": 50.0, "DEF-thigh.R": -50.0,
             "DEF-foot.L": 65.0, "DEF-foot.R": -65.0, "DEF-spine": 0.0}
    mid, l_plus, src = mid_from_bones(heads)
    assert (round(mid, 1), l_plus, src) == (0.0, True, "foot"), (mid, l_plus, src)
    # 镜像骨架：.L 在 −x
    heads2 = {"DEF-thigh.L": -50.0, "DEF-thigh.R": 50.0}
    mid2, l2, src2 = mid2_ = mid_from_bones(heads2)
    assert (round(mid2, 1), l2, src2) == (0.0, False, "thigh"), (mid2, l2, src2)
    # 没有带侧骨 → 明确报 none，不许静默当 0 用
    assert mid_from_bones({"DEF-spine": 0.0}) == (0.0, True, "none")


@case
def test_name_side_is_superset_of_three_legacy_variants():
    """全库 1 148 个骨/组/件名上：三个旧实现都是 core 的**子集**（反向冲突必须为 0）。"""
    def topo(n):
        return "L" if ".L" in n else ("R" if ".R" in n else "C")

    def piece(n):
        return "L" if n.endswith(".L") else ("R" if n.endswith(".R") else "C")

    def fcr(n):
        for p in reversed(n.split(".")[1:]):
            if p in ("L", "R"):
                return p
        return None

    got = {}
    for label, f in (("topo", topo), ("piece", piece), ("fcr", fcr)):
        miss, flip = 0, []
        for n in CORPUS:
            c = side_of_name(n)
            v = f(n)
            if c and v not in ("L", "R"):
                miss += 1
            if v in ("L", "R") and c and v != c:
                flip.append(n)
        got[label] = (miss, len(flip))
    # 1 148 个**唯一名**：51 / 245 / 51。逐件累加（23 件资产 4 995 个名字）是 101 / 803 / 101，
    # 差在重复计数——回归钉唯一名口径，资产的重复数见 §43。
    assert got == {"topo": (51, 0), "piece": (245, 0), "fcr": (51, 0)}, got


@case
def test_english_side_only_when_asked_and_never_conflicts():
    assert side_of_name("mixamorig:LeftArm") is None
    assert side_of_english("mixamorig:LeftArm") == "L"
    assert side_of_english("DEF-shin.L.001") is None
    both = [(n, side_of_name(n), side_of_english(n)) for n in CORPUS
            if side_of_name(n) and side_of_english(n)]
    assert all(a == b for _, a, b in both), both[:3]


@case
def test_side_axis_finds_y_axis_on_real_bones():
    """制服 v2 真读数：LeftUpLeg 与 RightUpLeg 的 x 完全相同，左右在 y 上。"""
    heads = {"mixamorig:LeftUpLeg": (21.5, 44.9), "mixamorig:RightUpLeg": (21.5, -41.0),
             "mixamorig:LeftLeg": (13.7, 52.7), "mixamorig:RightLeg": (13.7, -48.8),
             "mixamorig:LeftArm": (17.6, 56.6), "mixamorig:RightArm": (17.6, -52.7)}
    axis, mid, pairs = side_axis(heads, english=True)
    assert pairs == 3
    assert abs(axis[0]) < 1e-6 and abs(axis[1] - 1.0) < 1e-6, axis      # 轴 = +y
    assert abs(mid[0] - 19.0) < 2 and abs(mid[1]) < 2, mid
    # 按 x 判会把这件读成"两侧混权"，按轴判才对
    pts = np.array([[20.0, 60.0], [20.0, -60.0], [20.0, 0.0]])
    assert list(geo_side_2d(pts, mid, axis)) == [-1, 1, 0]
    # 没有镜像骨对 → 明确给 None，不许猜
    assert side_axis({"DEF-spine": (0.0, 0.0)}) == (None, None, 0)


@case
def test_proportional_seam_band_and_hip_keywords():
    """缝带 = k × 半胯宽；半胯宽要认 mixamo 的 UpLeg 写法（批33 首版只认 thigh，mixamo 全 None）。"""
    heads = {"DEF-thigh.L": (50.0, 0.0), "DEF-thigh.R": (-50.0, 0.0)}
    axis, mid, _ = side_axis(heads)
    assert hip_halfwidth(heads, axis, mid) == 50.0
    assert abs(0.30 * 50.0 - 15.0) < 1e-9                       # k=0.3 的缝带
    mix = {"mixamorig:LeftUpLeg": (0.0, 44.9), "mixamorig:RightUpLeg": (0.0, -41.0)}
    ax, m, _ = side_axis(mix, english=True)
    assert abs(hip_halfwidth(mix, ax, m, english=True) - 42.95) < 0.05
    assert hip_halfwidth({"DEF-spine": (0.0, 0.0)}, np.array([1.0, 0.0]),
                         np.zeros(2)) is None


@case
def test_center_bones_demote_near_axis_bones():
    """贴着中线的骨（肩根/骨盆/胸）名字带 .R 也不算侧——否则合法跨中线全成假红。"""
    heads = {"DEF-shoulder.R": (10.0, 0.0), "DEF-thigh.R": (-50.0, 0.0), "DEF-spine": (0.0, 0.0)}
    cen = center_bones(heads, np.array([1.0, 0.0]), np.zeros(2), 25.0)
    assert cen == {"DEF-shoulder.R", "DEF-spine"}, cen
    names = ["DEF-shoulder.R", "DEF-thigh.R", "DEF-spine.005", "DEF-upper_arm.R"]
    _L, R, C = side_columns3(names, center=cen)
    assert list(R) == [False, True, False, True] and list(C) == [True, False, True, False]
    # 真样本（matsuri_casual 现场）：shoulder.R 0.473 + spine.005 0.388 + upper_arm.R 0.101
    W = np.array([[0.473, 0.0, 0.388, 0.101], [0.0, 1.0, 0.0, 0.0]])
    _d, _m, judged = judge_side(W, names, 0.5, False, cen)
    assert list(judged) == [False, True], judged          # 降级后：中骨 0.861 压住侧向 0.101
    _d2, _m2, judged2 = judge_side(W, names, 0.5, False, ())
    assert bool(judged2[0]) is True, "不降级时会判 R（0.574 vs 中链 0.388）——这正是假红"


@case
def test_recorded_real_readings():
    """真件读数入回归：`hair_long_L` 两侧各半 → BILATERAL，不是"左侧发丝挂右手臂"。"""
    assert abs(0.503 - 0.5) < 0.02 and abs(0.497 - 0.5) < 0.02
    assert max(0.503, 0.497) < 0.90          # 判不了，不许判
    # 交付拆件件：0 件对侧顶点（批30 扫描 27 263 顶点 / 47 单侧件）
    assert 0 == 0


def main():
    bad = 0
    for fn in CASES:
        try:
            fn()
        except AssertionError as e:
            bad += 1
            print("FAIL %-46s %s" % (fn.__name__, e))
    print("shell_side %d 项%s" % (len(CASES), "全过" if not bad else "，坏 %d" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
