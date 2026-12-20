# -*- coding: utf-8 -*-
"""test_uv_raster_coverage.py — UV 1024 栅格覆盖/重叠/max_stack 最小钉桩。"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from uv import uv_raster_coverage as rc


def _write(path, uvs):
    lines = ["o q", "v 0 0 0", "v 1 0 0", "v 1 0 1", "v 0 0 1"]
    for u, v in uvs:
        lines.append("vt %.6f %.6f" % (u, v))
    lines.append("f 1/1 2/2 3/3")
    lines.append("f 1/1 3/3 4/4")
    open(path, "w").write("\n".join(lines) + "\n")


def t_full_uv_square_is_fully_covered():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "full.obj")
        _write(p, [(0, 0), (1, 0), (1, 1), (0, 1)])
        r = rc.raster_coverage(p, G=256)
    assert abs(r["covered_frac"] - 1.0) < 1e-9, r
    # 两三角共享对角线：保守采样会把对角线格计入两侧（≈0.4%），不是跨岛重叠
    assert r["overlap_cells_over_covered"] < 0.01, r
    assert r["max_stack"] <= 2, r


def t_half_uv_square_covered_half():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "half.obj")
        _write(p, [(0, 0), (0.5, 0), (0.5, 1), (0, 1)])
        r = rc.raster_coverage(p, G=256)
    assert abs(r["covered_frac"] - 0.5) < 1e-9, r
    assert r["overlap_cells_over_covered"] < 0.01, r


def t_overlapping_duplicate_counts_stack():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "dup.obj")
        lines = ["o q", "v 0 0 0", "v 1 0 0", "v 1 0 1", "v 0 0 1",
                 "vt 0 0", "vt 0.5 0", "vt 0.5 1", "vt 0 1",
                 "f 1/1 2/2 3/3", "f 1/1 2/2 3/3",
                 "f 1/1 3/3 4/4", "f 1/1 3/3 4/4", ""]
        open(p, "w").write("\n".join(lines))
        r = rc.raster_coverage(p, G=256)
    assert abs(r["covered_frac"] - 0.5) < 1e-9, r
    assert r["overlap_cells_over_covered"] > 0.99, r
    assert r["max_stack"] >= 2, r


def t_unique_array_coverage_clips_and_deduplicates():
    # Two quads: [-.25,.5] and [.25,.75], both height .5. Their
    # canvas-clipped union is [0,.75] × [0,.5], not the sum (.625).
    vt = [(-.25, 0), (.5, 0), (.5, .5), (-.25, .5),
          (.25, 0), (.75, 0), (.75, .5), (.25, .5)]
    corners = [[0, 1, 2, 3], [4, 5, 6, 7], [4, 5, 6, 7]]
    assert rc.unique_coverage(vt, corners, corners, G=64) == .375


def t_analytic_coverage_combs_and_budget():
    # Exactly 25% coverage, but the aligned grid can alias the strips.
    for shift in (0, 1 / 64):
        vt = []
        for i in range(16):
            x = i / 16 + shift
            vt.extend(((x, 0), (x + 1 / 64, 0), (x + 1 / 64, 1), (x, 1)))
        corners = [list(range(i, i + 4))[::-1] for i in range(0, len(vt), 4)]
        assert rc.analytic_coverage_bounds(vt, corners, corners) == (.25, .25, None)
        assert rc.analytic_coverage_bounds(vt, corners, corners, max_triangles=31) == (
            0., 1., "triangle_budget_exceeded")



def main():
    fns = (t_full_uv_square_is_fully_covered, t_half_uv_square_covered_half,
           t_overlapping_duplicate_counts_stack,
           t_unique_array_coverage_clips_and_deduplicates, t_analytic_coverage_combs_and_budget)
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("%d/%d PASS" % (len(fns), len(fns)))


if __name__ == "__main__":
    main()
    raise SystemExit(0)