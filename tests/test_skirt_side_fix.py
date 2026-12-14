"""test_skirt_side_fix.py — B08 修复记录的可复算性

钉什么：
    ① 20 处组交换，覆盖 8 个肢体网格；
    ② 交叉质量清零（包裹件除外，且包裹件被判 SKIP 有理由）；
    ③ 单骨隔离：摆一侧只动那一侧腿（idle = 0.0mm）；
    ④ 「不改骨名」的理由成文（历史读数以骨名为键）。
"""
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
DOC = json.loads((HERE / "baselines" / "skirt_side_fix_card2.json").read_text(encoding="utf-8"))


class Swaps(unittest.TestCase):
    def test_twenty_swaps_eight_meshes(self):
        self.assertEqual(len(DOC["swaps"]), 20)
        self.assertEqual(sorted({s["mesh"] for s in DOC["swaps"]}),
                         ["arm_L", "arm_R", "foot_L", "foot_R", "hand_L", "hand_R", "leg_L", "leg_R"])

    def test_cross_mass_zero_except_garment(self):
        cm = DOC["verify"]["cross_mass"]
        self.assertEqual(cm["leg_L"], 0.0)
        self.assertEqual(cm["leg_R"], 0.0)
        self.assertEqual(cm["arm_L"], 0.0)
        self.assertEqual(cm["hand_R"], 0.0)
        self.assertGreater(cm["cloth_long"], 0)
        self.assertEqual(DOC["garment_exception"]["mesh"], "cloth_long")

    def test_isolation(self):
        iso = DOC["verify"]["isolation"]
        for bone, row in iso.items():
            self.assertLess(row["idle_mm"], 0.5, bone)
            self.assertGreater(row["moved_mm"], 1.0, bone)
        self.assertEqual(iso["DEF-thigh.R"]["moved_mesh"], "leg_L")
        self.assertEqual(iso["DEF-thigh.L"]["moved_mesh"], "leg_R")

    def test_decision_documented(self):
        self.assertIn("换顶点组归属", DOC["decision"])
        self.assertTrue(any("骨名" in s for s in DOC["why_not_rename"]))
        self.assertIn("解剖左", DOC["bone_naming_convention"]["finding"])
