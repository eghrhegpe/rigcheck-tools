"""第十轮 P1：代理指标口径测试。重点不是算得对，而是**分母与匹配键**不会被人改着改着改错。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_proxy_metrics as PM  # noqa: E402

TOP = "f3616e21144478e5"


def k(v, region="front"):
    return PM.sample_key("cloth_long", TOP, v, region)


class Score(unittest.TestCase):
    def test_recall_denominator_is_truth_not_proxy(self):
        true = {k(1): 12.0, k(2): 11.0, k(3): 10.5, k(4): 10.1}   # 4 个真值点
        proxy = {k(1), k(2)}                                      # 只命中 2
        s = PM.score_pose(true, proxy)
        self.assertEqual((s["tp"], s["fp"], s["fn"]), (2, 0, 2))
        self.assertAlmostEqual(s["recall"], 0.5)
        self.assertAlmostEqual(s["precision"], 1.0)               # 代理没乱报

    def test_precision_penalises_false_positives(self):
        true = {k(1): 12.0}
        proxy = {k(1), k(9), k(10)}                                # 命中 1，乱报 2
        s = PM.score_pose(true, proxy)
        self.assertEqual((s["tp"], s["fp"], s["fn"]), (1, 2, 0))
        self.assertAlmostEqual(s["recall"], 1.0)
        self.assertAlmostEqual(s["precision"], 1 / 3)

    def test_empty_denominator_is_none_not_zero(self):
        s = PM.score_pose({}, {})
        self.assertIsNone(s["recall"])
        self.assertIsNone(s["precision"])

    def test_region_filter(self):
        true = {k(1, "front"): 12.0, k(2, "side"): 12.0}
        proxy = {k(1, "front")}
        s = PM.score_pose(true, proxy, region="side")
        self.assertEqual(s["true_count"], 1)                       # 只算 side
        self.assertEqual(s["fn"], 1)


class StableIdentity(unittest.TestCase):
    def test_same_vertex_across_angles_maps_to_same_key(self):
        self.assertEqual(PM.sample_key("cloth_long", TOP, 137, "front"),
                         PM.sample_key("cloth_long", TOP, 137, "front"))

    def test_different_topology_never_matches(self):
        a = PM.sample_key("cloth_long", TOP, 137)
        b = PM.sample_key("cloth_long", "0000000000000000", 137)
        self.assertNotEqual(a, b)

    def test_face_points_use_barycentric(self):
        a = PM.sample_key_face("cloth_long", TOP, 88, (0.25, 0.25, 0.5))
        b = PM.sample_key_face("cloth_long", TOP, 88, (0.25, 0.25, 0.5000004))
        c = PM.sample_key_face("cloth_long", TOP, 88, (0.5, 0.25, 0.25))
        self.assertEqual(a, b)          # 6 位以内视为同一点
        self.assertNotEqual(a, c)       # 重心不同就是不同点

    def test_split_roundtrip(self):
        d = PM.split_key(PM.sample_key("cloth_long", TOP, 7, "back"))
        self.assertEqual(d["vertex_id"], 7)
        self.assertEqual(d["region"], "back")
        self.assertEqual(d["topology"], TOP)


class Consistency(unittest.TestCase):
    def test_stable_across_angles(self):
        per = {"0": {k(1): PM.CLASS_HIT, k(2): PM.CLASS_MISS},
               "8": {k(1): PM.CLASS_HIT, k(2): PM.CLASS_MISS}}
        c = PM.consistency(per)
        self.assertEqual(c["eligible"], 2)
        self.assertEqual(c["stable"], 2)
        self.assertAlmostEqual(c["consistency"], 1.0)

    def test_flip_counts_as_changed(self):
        per = {"0": {k(1): PM.CLASS_HIT}, "8": {k(1): PM.CLASS_MISS}}
        c = PM.consistency(per)
        self.assertEqual(c["changed"], 1)
        self.assertAlmostEqual(c["consistency"], 0.0)

    def test_unmatched_not_forced_into_denominator(self):
        per = {"0": {k(1): PM.CLASS_HIT, k(2): PM.CLASS_MISS}, "8": {k(1): PM.CLASS_HIT}}
        c = PM.consistency(per)          # k(2) 只在一个角度出现 → UNMATCHED
        self.assertEqual(c["eligible"], 1)
        self.assertEqual(c["consistency"], 1.0)
        self.assertEqual(c["unmatched"], 0)   # 出现过就不算 unmatched

    def test_invalid_is_not_miss(self):
        per = {"0": {k(1): PM.CLASS_INVALID}, "8": {k(1): PM.CLASS_INVALID}}
        c = PM.consistency(per)
        self.assertEqual(c["invalid"], 1)
        self.assertEqual(c["class_hist"][PM.CLASS_MISS], 0)
        self.assertEqual(c["stable"], 1)      # 一直 INVALID 也算稳定，但类别分开报

    def test_invalid_overrides_hit(self):
        cls = PM.classify_pose({k(1)}, {k(1)}, invalid_keys={k(1)})
        self.assertEqual(cls[k(1)], PM.CLASS_INVALID)

    def test_empty_is_none(self):
        self.assertIsNone(PM.consistency({})["consistency"])


class Aggregate(unittest.TestCase):
    def test_pooled_denominator_not_mean_of_ratios(self):
        a = PM.score_pose({k(1): 1.0}, {k(1)})                       # recall 1.0
        b = PM.score_pose({k(2): 1.0, k(3): 1.0, k(4): 1.0}, set())  # recall 0.0
        g = PM.aggregate([a, b])
        self.assertEqual(g["tp"], 1)
        self.assertEqual(g["fn"], 3)
        self.assertAlmostEqual(g["recall"], 0.25)                    # 不是 (1.0+0.0)/2


if __name__ == "__main__":
    unittest.main()