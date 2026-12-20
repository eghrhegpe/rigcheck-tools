# -*- coding: utf-8 -*-
"""clearance_screen 的合成夹具回归：方向筛选驱动器的位移账、拓扑断言与落盘。"""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "part"))
from diagnostics.experiment import clearance_screen as CS  # noqa: E402

_CUBE_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0),
           (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
_CUBE_F = [(1, 3, 2), (1, 4, 3), (5, 6, 7), (5, 7, 8),
           (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
           (3, 4, 8), (3, 8, 7), (4, 1, 5), (4, 5, 8)]
# 第二件：x=12mm 的一小片（与立方体不相交，位于 +x 侧）
_PLATE_V = [(12, 3, 3), (12, 7, 3), (12, 7, 7), (12, 3, 7)]
_PLATE_F = [(9, 10, 11, 12)]


def _write_syn(d):
    p = os.path.join(d, "syn.obj")
    with open(p, "w", encoding="utf-8") as f:
        for x, y, z in _CUBE_V + _PLATE_V:
            f.write("v %.6f %.6f %.6f\n" % (x * 0.001, y * 0.001, z * 0.001))
        for fc in _CUBE_F + _PLATE_F:
            f.write("f " + " ".join(str(i) for i in fc) + "\n")
    return p


class T(unittest.TestCase):
    def test_away_screen_ledger(self):
        d = tempfile.mkdtemp(prefix="cs_")
        base = _write_syn(d)
        out = tempfile.mkdtemp(prefix="csout_")
        r = CS.screen(base, out, shells=[1], dirs=[("away", 2.0)], from_part=0,
                      skip_true_depth=True)
        self.assertEqual(CS.TOOL, r["tool"])
        self.assertEqual(1, len(r["rows"]))
        row = r["rows"][0]
        self.assertTrue(row["ok"], row.get("error"))
        self.assertTrue(row["topology_equal"], "只动顶点坐标，拓扑必须全等")
        self.assertEqual(4, row["moved"])
        self.assertAlmostEqual(2.0, row["mag_max_mm"], 2)
        self.assertAlmostEqual(2.0, row["mag_p50_mm"], 2)
        self.assertEqual(4, row["verts_moved_apply"])
        self.assertAlmostEqual(1.0, row["unit_dir_mean"][0], 2, "away 应沿 +x 推")
        self.assertAlmostEqual(0.0, row["unit_dir_mean"][1], 2)
        self.assertIsNotNone(row["dot_normal"])
        self.assertGreater(row["dot_normal"]["p50"], 0.95, "位移方向与最近伙伴外法线同向")
        self.assertEqual(0, row["pairs_all"])
        # 落盘
        self.assertTrue(os.path.exists(os.path.join(out, "screen.csv")))
        with open(os.path.join(out, "screen.csv"), encoding="utf-8") as f:
            rr = list(csv.DictReader(f))
        self.assertEqual(1, len(rr))
        self.assertEqual("1", rr[0]["shell"])
        with open(os.path.join(out, "screen.json"), encoding="utf-8") as f:
            js = json.load(f)
        self.assertEqual("clearance_screen", js["tool"])
        self.assertTrue(os.path.exists(row["trial"]), "默认保留试件 OBJ")

    def test_true_depth_buried_fields(self):
        """开真深度路径：行里必带 buried_gt/buried_delta_gt，base 记 buried_gt，候选口径默认 all_cross。"""
        d = tempfile.mkdtemp(prefix="cs_")
        base = _write_syn(d)
        out = tempfile.mkdtemp(prefix="csout_")
        r = CS.screen(base, out, shells=[1], dirs=[("away", 2.0)], from_part=0,
                      skip_true_depth=False, drop_trials=True)
        self.assertEqual("all_cross", r["candidate_mode"])
        b = r["base_stats"]["true"]
        self.assertIn("buried_gt", b)
        row = r["rows"][0]
        self.assertIn("buried_gt", row)
        self.assertEqual(set(row["buried_gt"]), set(row["buried_delta_gt"]))
        self.assertFalse(os.path.exists(row["trial"]), "drop_trials 应删试件")
        self.assertEqual("miss", r["cache"]["disk_status"])
        self.assertTrue(os.path.exists(os.path.join(out, "true_depth_cache.json")))
        # 同输入同配置重跑：命中磁盘缓存
        r2 = CS.screen(base, out, shells=[1], dirs=[("away", 2.0)], from_part=0,
                       skip_true_depth=False, drop_trials=True)
        self.assertEqual("hit", r2["cache"]["disk_status"])
        self.assertGreaterEqual(r2["cache"]["disk_loaded"], 0)
        with open(os.path.join(out, "screen.json"), encoding="utf-8") as f:
            js = json.load(f)
        self.assertEqual(r2["cache"]["fingerprint"], js["cache"]["fingerprint"])

    def test_disk_cache_roundtrip_mismatch_and_corrupt(self):
        d = tempfile.mkdtemp(prefix="csc_")
        p = os.path.join(d, "c.json")
        fp = {"schema": 1, "base_sha16": "abc", "line_mm": 5.0}
        ent = {("v", 3, 1): (0.01, 0.0, True, False),
               ("p", 2, 1.0, 2.0, 3.0): (0.02, 1.0, False, True)}
        CS.save_disk_cache(p, fp, ent)
        got, st = CS.load_disk_cache(p, fp)
        self.assertEqual("hit", st)
        self.assertEqual(ent, got)
        got2, st2 = CS.load_disk_cache(p, dict(fp, line_mm=13.0))
        self.assertEqual("invalid:fingerprint_mismatch", st2)
        self.assertEqual({}, got2)
        with open(p, "w", encoding="utf-8") as f:
            f.write("{not json")
        got3, st3 = CS.load_disk_cache(p, fp)
        self.assertEqual({}, got3)
        self.assertTrue(st3.startswith("invalid:"))
        self.assertEqual(({}, "miss"), CS.load_disk_cache(os.path.join(d, "nope.json"), fp))

    def test_bad_dir_spec_rejected(self):
        with self.assertRaises(ValueError):
            CS.parse_dirs("away")
        self.assertEqual([("away", 2.0), ("radial", -1.5)], CS.parse_dirs("away:2,radial:-1.5"))
        self.assertEqual([("translate", 2.0, "0,0,1")], CS.parse_dirs("translate:0,0,1:2"))


if __name__ == "__main__":
    unittest.main(verbosity=2)