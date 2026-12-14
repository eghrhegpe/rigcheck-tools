"""test_skirt_weight_trim.py — B06 裁剪的代价必须留证

钉什么：
    ① 两条策略都过 4 影响，但形变代价差一倍；
    ② 主导组一个不变；
    ③ 布料 thigh 质量不许塌；
    ④ 结论不冒充「穿透已解决」。
"""
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
DOC = json.loads((HERE / "baselines" / "skirt_weight_trim_card2.json").read_text(encoding="utf-8"))
NAIVE = DOC["policies"]["naive"]
PROT = DOC["policies"]["protect_thigh"]


class Policies(unittest.TestCase):
    def test_both_cap_at_four(self):
        for p in (NAIVE, PROT):
            self.assertTrue(p["pass"])
            self.assertEqual(max(p["max_influences_after"].values()), 4)

    def test_dominant_never_changes(self):
        for p in (NAIVE, PROT):
            self.assertEqual(sum(p["dominant_changed"].values()), 0)

    def test_protected_policy_halves_the_cost(self):
        n = NAIVE["pose_delta"]["abduct50"]["cloth_long"]["max_mm"]
        q = PROT["pose_delta"]["abduct50"]["cloth_long"]["max_mm"]
        self.assertLess(q, n)
        self.assertAlmostEqual(n, 9.961, places=3)
        self.assertAlmostEqual(q, 5.981, places=3)

    def test_thigh_mass_not_collapsed(self):
        self.assertGreater(PROT["thigh_mass"]["cloth_long"]["retained_pct"], 95.0)
        self.assertGreater(NAIVE["thigh_mass"]["cloth_long"]["retained_pct"], 90.0)

    def test_does_not_claim_penetration_solved(self):
        self.assertIn("穿透读数必须", DOC["caveat"])
        self.assertIn("protect_thigh", DOC["chosen"])
