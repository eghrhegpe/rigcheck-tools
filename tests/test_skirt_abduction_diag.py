"""test_skirt_abduction_diag.py — 外展/内收的动作身份纠错

钉什么：
    ① world_y 对右腿是内收、对左腿是外展（同一 axis 名两侧不是同一动作）；
    ② 真外展 50° 的读数存在且远小于 36 格表里那个「外展 severe 34.02」；
    ③ 侧映射缺陷有可复现证据（摆 R 只动 leg_R）。
"""
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
DOC = json.loads((HERE / "baselines" / "skirt_abduction_diag.json").read_text(encoding="utf-8"))


class Sign(unittest.TestCase):
    def test_right_is_adduction_left_is_abduction(self):
        sc = DOC["sign_check"]
        self.assertIn("内收", sc["R"]["anatomical"])
        self.assertIn("外展", sc["L"]["anatomical"])
        self.assertLess(sc["R"]["hip_x_m"], 0)
        self.assertGreater(sc["L"]["hip_x_m"], 0)
        self.assertEqual(sc["R"]["travel_dir_deg"], sc["L"]["travel_dir_deg"])
        self.assertLess(sc["R"]["travel_dir_deg"], 360.0)

    def test_true_abduction_numbers(self):
        t = DOC["abduct_50deg_bone_follow"]
        self.assertAlmostEqual(t["R"]["max_mm"], 21.75, places=2)
        self.assertAlmostEqual(t["L"]["max_mm"], 12.83, places=2)
        self.assertEqual(t["R"]["axis"], "abduct")
        self.assertLess(t["R"]["max_mm"], 34.02)

    def test_world_y_readings_preserved(self):
        w = DOC["world_y_50deg_bone_follow"]
        self.assertAlmostEqual(w["R"]["max_mm"], 18.68, places=2)
        self.assertEqual(w["R"]["points_over_10mm"], 36)
        self.assertEqual(w["R"]["points_per_column"], {"0": 36})
        self.assertAlmostEqual(w["L"]["max_mm"], 0.85, places=2)

    def test_rig_defect_evidence(self):
        f = DOC["rig_defect"]
        self.assertIn("leg_R", f["evidence"])
        self.assertIn("79mm", f["impact"])
        self.assertIn("不可引用", f["must_fix_before"])
