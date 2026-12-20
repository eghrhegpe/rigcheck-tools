"""合成输入覆盖比例拒绝、过渡、左右和四骨上限。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.rig.rig_leg_repair import eligible, lower_weights


class LegRepairTest(unittest.TestCase):
    def test_bilateral_short_only(self):
        short = (70, 243)
        normal = (197, 178)
        self.assertTrue(eligible([short, short]))
        for other in [normal, (0, 243), (240, 70), (float("nan"), 230)]:
            self.assertFalse(eligible([short, other]))
        self.assertFalse(eligible([normal, normal]))

    def test_leg_and_skirt(self):
        for side in "LR":
            for height in range(51):
                for limb in [True, False]:
                    w = lower_weights(.06, 0, height / 100, side, limb, {"DEF-hips": 1})
                    self.assertAlmostEqual(sum(w.values()), 1)
                    self.assertLessEqual(len(w), 4)
                    self.assertTrue(all(k in ("DEF-hips", "DEF-spine") or k.endswith("." + side) for k in w))
                    if not limb:
                        self.assertTrue(all("shin" not in k and "foot" not in k for k in w))

    def test_upper_thigh_seam(self):
        for x in (.01, .05, .078):
            a, b = [lower_weights(x, 0, .35, "L", leg, {}) for leg in (True, False)]
            self.assertEqual(a, b)
        self.assertNotIn("DEF-thigh.L", lower_weights(0, 0, .48, "L", False, {}))

    def test_joint_centres(self):
        self.assertEqual(lower_weights(.04, 0, 0, "R", True, {}), {"DEF-foot.R": 1.0})
        w = lower_weights(.04, 0, .25, "L", True, {})
        self.assertAlmostEqual(w["DEF-shin.L"], .5)
        self.assertAlmostEqual(w["DEF-thigh.L"], .5)

    def test_torso_transition(self):
        # 髋部不应在接回腰线前仍完全由 hips 驱动。
        w = lower_weights(.06, 0, .46, "L", False, {"DEF-hips": .5, "DEF-spine": .5})
        self.assertGreater(w["DEF-spine"], .4)
        original = {"DEF-hips": .45, "DEF-spine": .45, "DEF-chest": .1}
        self.assertEqual(lower_weights(.06, 0, .5, "L", False, original), original)

    def test_no_empty_or_oversubscribed_output(self):
        original = {"bone" + str(i): .1 for i in range(10)}
        w = lower_weights(.06, 0, .49, "L", False, original)
        self.assertEqual(len(w), 4)
        self.assertAlmostEqual(sum(w.values()), 1)
        with self.assertRaises(ValueError):
            lower_weights(.06, 0, .5, "L", False, {})


if __name__ == "__main__":
    unittest.main()
