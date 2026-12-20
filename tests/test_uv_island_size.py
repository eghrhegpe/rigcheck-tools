# -*- coding: utf-8 -*-
"""test_uv_island_size.py — UV 岛按面数分桶的最小钉桩（纯 Python，不依赖外部资产）。"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_island_size as s


def t_bucket_boundaries():
    assert [s.face_bucket(n) for n in (101, 100, 31, 30, 11, 10, 3, 2, 1)] == [0, 1, 1, 2, 2, 3, 3, 4, 4]


def t_two_islands_buckets_and_area():
    # 岛 A：4 个共边三角（3–10 面桶）；岛 B：1 个独立三角（1–2 面微岛桶）
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (2, 0, 0), (0, 2, 0),          # A 的两个外侧点
             (10, 0, 0), (11, 0, 0), (10, 1, 0)]  # B
    tris = [(1, 2, 3), (1, 3, 4), (2, 5, 3), (1, 4, 6), (7, 8, 9)]
    lines = ["# test"]
    for x, y, z in verts:
        lines.append("v %g %g %g" % (x, y, z))
    for i in range(1, len(verts) + 1):
        lines.append("vt %g %g" % ((i % 3) * 0.1, (i % 2) * 0.1))
    for a, b, c in tris:
        lines.append("f %d/%d %d/%d %d/%d" % (a, a, b, b, c, c))
    with tempfile.NamedTemporaryFile("w", suffix=".obj", delete=False, encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
        path = fh.name
    try:
        d = s.compute(path)
        assert d["n_islands"] == 2, "应读 2 个拓扑 UV 岛，实读 %d" % d["n_islands"]
        assert d["summary"][3]["islands"] == 1, "4 面岛应落在 3–10 面桶"
        assert d["summary"][4]["islands"] == 1, "单面岛应落在 1–2 面微岛桶"
        assert abs(d["small_area3_frac"] - 1.0) < 1e-6
        assert sum(d["summary"][b]["faces"] for b in range(5)) == 5
    finally:
        os.unlink(path)

def t_degenerate_polygon_centroid_falls_back_to_vertex_average():
    verts = [(0, 0, 0), (1, 0, 0), (2, 0, 0)]
    area, centroid = s._poly_area_centroid(verts, [1, 2, 3])
    assert area == 0.0 and centroid == [1.0, 0.0, 0.0], (area, centroid)

def main():
    for fn in (t_bucket_boundaries, t_two_islands_buckets_and_area,
               t_degenerate_polygon_centroid_falls_back_to_vertex_average):
        fn()
        print("PASS %s" % fn.__name__)
    print("3/3 PASS")


if __name__ == "__main__":
    main()
    sys.exit(0)
