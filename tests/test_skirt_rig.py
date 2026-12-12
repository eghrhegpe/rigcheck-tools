"""test_skirt_rig.py — 裙骨环的权重分配纯函数（SwayRig 口径：8 链 × 3 节 + 腰口锁）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from skirt import skirt_rig


class SectorTest(unittest.TestCase):
    def test_two_nearest_chains_sum_to_one(self):
        w = skirt_rig.sector_weights(22.5, 8)
        self.assertAlmostEqual(sum(w.values()), 1.0)
        self.assertEqual(set(w), {0, 1})

    def test_wraps_across_zero(self):
        w = skirt_rig.sector_weights(355, 8)
        self.assertEqual(set(w), {7, 0})
        self.assertGreater(w[0], w[7])   # 355° 离第 0 链（360°）只有 5°


class VerticalTest(unittest.TestCase):
    def test_mid_blends_two_segments(self):
        w = skirt_rig.vertical_weights(0.5, 3)
        self.assertEqual(set(w), {1, 2})

    def test_hem_clamps_last(self):
        w = skirt_rig.vertical_weights(1.0, 3)
        self.assertEqual(w, {2: 1.0})

    def test_waist_clamps_first(self):
        self.assertEqual(skirt_rig.vertical_weights(0.0, 3), {0: 1.0})


class LockTest(unittest.TestCase):
    def test_waist_full_lock(self):
        self.assertEqual(skirt_rig.top_lock(0.0), 1.0)

    def test_below_band_no_lock(self):
        self.assertEqual(skirt_rig.top_lock(0.3), 0.0)


if __name__ == "__main__":
    unittest.main()
