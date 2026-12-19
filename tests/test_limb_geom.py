"""test_limb_geom.py — 部位探针的纯函数判据（裸 python，不开 Blender）

    python3 _rigcheck/test_limb_geom.py

钉住的是「悄悄错」的那几处：侧别、词干归一、色带端点、投影边界、取景尺度。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.geometry.limb_geom import (  # noqa: E402
    side_of, bare, split_bone, heat, project, bary_grid, frame_scale, seg_dist,
    dominant_seg_dist,
)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def test_side_middle():
    # DEF-shin.L.001 是 L（曾漏判 → 同侧骨被算成「本腿之外」，误报 CONTAM）
    assert side_of("DEF-shin.L.001") == "L"
    assert side_of("ORG-foot.R.002") == "R"


@case
def test_side_tail():
    assert side_of("foot_fk.L") == "L"
    assert side_of("thigh_ik.R") == "R"
    assert side_of("DEF-spine") is None


@case
def test_bare():
    assert bare("DEF-foot.L") == "foot"
    assert bare("foot_fk.L") == "foot"
    assert bare("MCH-thigh_tweak.L.001") == "thigh"
    assert bare("VIS_thigh_ik_pole.L") == "thigh"


@case
def test_split_bone():
    assert split_bone("foot_fk.L") == ("foot_fk", "L")
    assert split_bone("DEF-foot.R") == ("DEF-foot", "R")
    assert split_bone("root") == ("root", None)


@case
def test_heat_ends():
    lo = heat(np.array([0.0]))[0]
    hi = heat(np.array([1.0]))[0]
    assert lo[2] > lo[0] and lo[2] > lo[1]      # 0 = 蓝
    assert hi[0] > hi[2] and hi[0] > hi[1]      # 1 = 红
    mid = heat(np.array([0.5]))[0]
    assert 0.0 <= mid.min() and mid.max() <= 1.0


@case
def test_heat_clip():
    out = heat(np.array([-3.0, 7.0]))
    assert np.allclose(out[0], heat(np.array([0.0]))[0])
    assert np.allclose(out[1], heat(np.array([1.0]))[0])


@case
def test_project_bounds():
    center = np.zeros(3)
    horiz, up = np.array([1.0, 0, 0]), np.array([0, 0, 1.0])
    x, y, ok = project(np.array([[0, 0, 0], [2.0, 0, 0]]), center, horiz, up, 2.0, 101)
    assert ok[0] and abs(x[0] - 50) < 1e-6 and abs(y[0] - 50) < 1e-6   # 居中
    assert not ok[1]                                                   # 尺度外 → 丢


@case
def test_frame_scale():
    pts = np.array([[0, 0, 0], [1.0, 0, 0], [0, 0, 2.0]])
    center, scale = frame_scale(pts, np.array([1.0, 0, 0]), np.array([0, 0, 1.0]), pad=1.0)
    assert np.allclose(center, [0.5, 0, 1.0])
    assert abs(scale - 2.0) < 1e-9     # 取跨度大的一轴


@case
def test_bary_grid_size():
    assert len(bary_grid(1)) == 3
    assert len(bary_grid(12)) == 91
    assert np.allclose(bary_grid(4).sum(axis=1), 1.0)   # 权重和为 1


@case
def test_seg_dist():
    """点到骨段的距离：中点垂距 / 端点外按点距 / 退化骨不炸。"""
    h, t = np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, 10.0])
    d = seg_dist(np.array([[3.0, 0.0, 5.0], [0.0, 0.0, -4.0], [3.0, 4.0, 20.0]]), h, t)
    assert abs(d[0] - 3.0) < 1e-9            # 段中垂距
    assert abs(d[1] - 4.0) < 1e-9            # 段外 → 到端点
    assert abs(d[2] - 11.1803398875) < 1e-6  # 斜向段外（(3,4,10) 到 (0,0,10)）
    deg = seg_dist(np.array([[1.0, 0.0, 0.0]]), np.zeros(3), np.zeros(3))
    assert abs(deg[0] - 1.0) < 1e-9          # 退化骨


@case
def test_dominant_seg_dist():
    co = np.array([[0.0, 3.0, 0.0], [0.0, 4.0, 0.0], [9.0, 9.0, 9.0]])
    names = ["A", "Missing"]
    dom = np.array([0, 0, -1], dtype=np.int32)
    segs = {"A": (np.zeros(3), np.array([0.0, 0.0, 10.0]))}
    d = dominant_seg_dist(co, names, dom, segs)
    assert abs(d[0] - 3.0) < 1e-9 and abs(d[1] - 4.0) < 1e-9
    assert np.isinf(d[2])


def main() -> int:
    ensure_utf8_stdio()
    bad = 0
    for fn in CASES:
        try:
            fn()
            print(f"  [OK] {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"  [FAIL] {fn.__name__} {e}")
    print(f"判词: {'LIMBGEOM_FAIL' if bad else 'LIMBGEOM_OK'} ({len(CASES) - bad}/{len(CASES)})")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
