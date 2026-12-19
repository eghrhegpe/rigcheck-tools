# -*- coding: utf-8 -*-
"""si_split 深度线：默认按 1× 中位边长，口径不许再退回固定 mm / 1% 对角线。

负控重点（2026-12-15）：
  · 线必须随资产尺度走 —— 同一份几何放大 10 倍，1× 线的 mm 值要跟着 ×10，条数不变；
  · 三条线的计数必须单调（线越高、过线的对越少），反了就是比较符号写错；
  · same_gt1edge / cross_gt1edge 必须与 depth_lines[1] 同源，不许另算一套。
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from si import si_split   # noqa: E402

TINY = """v 0 0 0
v 10 0 0
v 10 0 10
v 0 0 10
v 2 1 -1
v 8 1 -1
v 8 1 11
v 2 1 11
f 1 2 3
f 1 3 4
f 5 6 7
f 5 7 8
"""


def _write(obj_text, scale=1.0):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "tiny.obj")
    out = []
    for ln in obj_text.splitlines():
        if ln.startswith("v "):
            _, x, y, z = ln.split()
            out.append("v %.6f %.6f %.6f" % (float(x) * scale, float(y) * scale, float(z) * scale))
        else:
            out.append(ln)
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return p


class EdgeScaleTest(unittest.TestCase):
    def test_median_edge_of_unit_square(self):
        """10×10 的方片：四条边各 10 个单位，返回值以 mm 计 → 10000。"""
        p = _write(TINY)
        verts = si_split._verts_of_obj(p)
        faces = si_split._faces_of_obj(p)
        med, mean = si_split._edge_scale_mm(verts, faces)
        self.assertAlmostEqual(med, 10000.0, places=3)
        # 平均边长受那条对角边（14.14）与 6/12 的边影响，只能断言量级与方向，不钉死数值
        self.assertTrue(mean and 9000.0 < mean < 12000.0, "mean=%r" % mean)

    def test_scale_covariance(self):
        """把整个网格放大 10 倍：中位边长 ×10（这条保证「深度线随资产尺度走」不是口号）。"""
        a = si_split._edge_scale_mm(si_split._verts_of_obj(_write(TINY)),
                                    si_split._faces_of_obj(_write(TINY)))[0]
        b = si_split._edge_scale_mm(si_split._verts_of_obj(_write(TINY, scale=10.0)),
                                    si_split._faces_of_obj(_write(TINY, scale=10.0)))[0]
        self.assertAlmostEqual(b / a, 10.0, places=6)

    def test_empty_mesh_is_none_not_zero(self):
        """没有面 → 尺度是 None（不是 0）。0 会让「> 0 mm」把所有对都算过线。"""
        d = tempfile.mkdtemp()
        p = os.path.join(d, "v.obj")
        with open(p, "w", encoding="utf-8") as f:
            f.write("v 0 0 0\nv 1 0 0\n")
        self.assertEqual(si_split._edge_scale_mm(si_split._verts_of_obj(p), []), (None, None))


class DepthLineTest(unittest.TestCase):
    def test_default_lines_are_half_one_two_edges(self):
        p = _write(TINY)
        r = si_split.split(p)
        med = r["median_edge_mm"]
        self.assertTrue(med and med > 0)
        self.assertEqual(len(r["depth_lines"]), 3)
        for k, f in ((0, 0.5), (1, 1.0), (2, 2.0)):
            self.assertAlmostEqual(r["depth_lines"][k]["mm"], f * med, places=1)

    def test_counts_are_monotone_in_line(self):
        """线越高，过线的对只能越少。反了就是比较符号写错（会把浅穿报成深穿）。"""
        r = si_split.split(_write(TINY))
        for key in ("same", "cross"):
            vals = [L[key] for L in r["depth_lines"]]
            self.assertEqual(vals, sorted(vals, reverse=True), "%s 不单调：%r" % (key, vals))

    def test_one_edge_fields_share_source_with_depth_lines(self):
        """same_gt1edge 必须就是 depth_lines[1] 的数，不能另算一套口径。"""
        r = si_split.split(_write(TINY))
        self.assertEqual(r["same_gt1edge"], r["depth_lines"][1]["same"])
        self.assertEqual(r["cross_gt1edge"], r["depth_lines"][1]["cross"])

    def test_explicit_lines_override(self):
        """显式给一条线时不再声称「1× 中位边长」（不能既覆盖口径又留着同名结论）。"""
        r = si_split.split(_write(TINY), lines_mm=[1.0])
        self.assertEqual(len(r["depth_lines"]), 1)
        self.assertIsNone(r["same_gt1edge"])
        self.assertIsNone(r["cross_gt1edge"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
