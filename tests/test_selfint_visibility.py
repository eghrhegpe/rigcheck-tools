# -*- coding: utf-8 -*-
"""selfint_visibility 的合成夹具回归：闭合立方体外露面可见、体内薄片看不见。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mesh import mesh_selfint_visibility as SV  # noqa: E402

_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0),
      (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
_F = [(1, 3, 2), (1, 4, 3), (5, 6, 7), (5, 7, 8),
      (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
      (3, 4, 8), (3, 8, 7), (4, 1, 5), (4, 5, 8)]
# 体内薄片（三角，面号 12）：被立方体完全包住，任何方向第一命中都打不到它
_PLATE = [(4, 4, 5), (6, 4, 5), (5, 6, 5)]


class T(unittest.TestCase):
    def _fixture(self):
        d = tempfile.mkdtemp(prefix="vis_")
        p = os.path.join(d, "syn.obj")
        with open(p, "w", encoding="utf-8") as f:
            for x, y, z in _V + _PLATE:
                f.write("v %.6f %.6f %.6f\n" % (x * 0.001, y * 0.001, z * 0.001))
            for fc in _F + [(9, 10, 11)]:
                f.write("f " + " ".join(str(i) for i in fc) + "\n")
        ev = os.path.join(d, "cluster_evidence.json")
        rows = [
            dict(cid="C_visible", part_ids=[0, 1], band="x", raw_pairs=10, depth_max=15.0,
                 representative_faces=[[0, 1]]),
            dict(cid="C_hidden", part_ids=[0, 1], band="x", raw_pairs=4, depth_max=14.0,
                 representative_faces=[[12]]),
            dict(cid="C_mixed", part_ids=[0, 1], band="x", raw_pairs=6, depth_max=16.0,
                 representative_faces=[[12, 0]]),
            dict(cid="C_shallow", part_ids=[0, 1], band="x", raw_pairs=99, depth_max=2.0,
                 representative_faces=[[12]]),
        ]
        with open(ev, "w", encoding="utf-8") as f:
            json.dump(dict(cluster_rows=rows), f)
        return p, ev, d

    def test_visible_and_hidden_clusters(self):
        obj, ev, d = self._fixture()
        r = SV.analyze(obj, ev, outdir=d, min_depth_mm=13.0, dirs_n=8, calib_faces=12, seed=7)
        by = {c["cid"]: c for c in r["clusters"]}
        self.assertNotIn("C_shallow", by, "低于 min_depth_mm 的簇不进")
        self.assertEqual(1.0, by["C_visible"]["seen_ratio"])
        self.assertEqual(0.0, by["C_hidden"]["seen_ratio"], "体内薄片不可见")
        self.assertEqual(0.5, by["C_mixed"]["seen_ratio"])
        self.assertEqual(20, r["pairs"], "10 + 4 + 6")
        self.assertEqual(16, r["pairs_seen"], "seen_ratio≥0.5：10 + 6")
        self.assertEqual(4, r["pairs_hidden"])
        self.assertEqual(4, r["pairs_all_hidden"])
        self.assertIsNotNone(r["calibration"])
        self.assertTrue(os.path.exists(os.path.join(d, "visibility.json")))

    def test_all_clusters_and_calib_gate(self):
        obj, ev, d = self._fixture()
        r = SV.analyze(obj, ev, outdir=None, min_depth_mm=13.0, all_clusters=True,
                       dirs_n=8, calib_faces=12, seed=7, calib_ref=0.99, calib_tol=0.01)
        self.assertEqual(4, r["clusters_n"])
        self.assertFalse(r["calibration"]["ok"], "标定差得远必须判不过")


if __name__ == "__main__":
    unittest.main(verbosity=2)