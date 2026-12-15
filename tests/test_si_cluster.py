# -*- coding: utf-8 -*-
"""si_cluster 的负控：聚簇、分带、裁决三条都不许「看着像对」。

负控重点（2026-12-15）：
  · 相邻三角形同一处穿透必须并成 1 簇 —— 否则 892 对会被报成 892 个缺陷（本轮最容易被误读的地方）；
  · 两处真分离的穿透不许并成 1 簇 —— 否则工作量被低估，clearance 排不出批次；
  · 带边界半开，不许同一 y 落进两个带；落在 [0,1] 之外也不许返回 None；
  · 裁决 C 必须能被触发（否则「全身分散」这一档形同不存在）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import si_cluster as SC   # noqa: E402


class BandTest(unittest.TestCase):
    def test_half_open_boundaries(self):
        self.assertEqual(SC.band_of(0.79), "头/发饰")
        self.assertEqual(SC.band_of(0.78), "头/发饰")
        self.assertEqual(SC.band_of(0.7799), "胸/肩袖")
        self.assertEqual(SC.band_of(0.60), "胸/肩袖")
        self.assertEqual(SC.band_of(0.5999), "腰腹/裙")
        self.assertEqual(SC.band_of(0.45), "腰腹/裙")
        self.assertEqual(SC.band_of(0.25), "臀腿")
        self.assertEqual(SC.band_of(0.2499), "小腿/脚")

    def test_out_of_range_falls_back_not_none(self):
        self.assertEqual(SC.band_of(1.4), "头/发饰")
        self.assertEqual(SC.band_of(-0.2), "小腿/脚")


class ClusterTest(unittest.TestCase):
    def test_adjacent_hits_merge_into_one_cluster(self):
        """同一处穿透被 12 个相邻三角形命中：必须并成 1 簇，原始数保留 12。"""
        pts = [(100.0 + i * 2.0, 50.0, 10.0) for i in range(12)]
        groups = SC._cluster_points(pts, 10.0)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 12)

    def test_two_separated_regions_stay_two(self):
        """两处相距 200 mm 的穿透不许并簇——否则批次排不出来。"""
        pts = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (300.0, 0.0, 0.0), (302.0, 0.0, 0.0)]
        groups = SC._cluster_points(pts, 10.0)
        self.assertEqual(len(groups), 2)
        self.assertEqual(sorted(len(g) for g in groups), [2, 2])

    def test_radius_is_inclusive_at_exactly_radius(self):
        self.assertEqual(len(SC._cluster_points([(0, 0, 0), (10.0, 0, 0)], 10.0)), 1)
        self.assertEqual(len(SC._cluster_points([(0, 0, 0), (10.1, 0, 0)], 10.0)), 2)

    def test_chain_merge(self):
        """A–B 相邻、B–C 相邻、A–C 远离：连通传递必须并成一簇（单链不是断开）。"""
        pts = [(0, 0, 0), (9, 0, 0), (18, 0, 0)]
        self.assertEqual(len(SC._cluster_points(pts, 10.0)), 1)

    def test_empty(self):
        self.assertEqual(SC._cluster_points([], 10.0), [])


class PctTest(unittest.TestCase):
    def test_known_quantiles(self):
        self.assertEqual(SC._pct([1.0, 2.0, 3.0, 4.0, 5.0], 0.5), 3.0)
        self.assertAlmostEqual(SC._pct([1.0, 2.0, 3.0, 4.0, 5.0], 0.95), 4.8)
        self.assertIsNone(SC._pct([], 0.5))


class VerdictTest(unittest.TestCase):
    def test_a_when_few_clusters_concentrated(self):
        code, _ = SC._verdict(pair_count=3, cluster_count=5, top3_share=0.86, max_clusters_per_pair=2)
        self.assertEqual(code, "A")

    def test_b_when_more_clusters(self):
        code, _ = SC._verdict(pair_count=8, cluster_count=14, top3_share=0.55, max_clusters_per_pair=4)
        self.assertEqual(code, "B")

    def test_c_when_diffuse(self):
        code, _ = SC._verdict(pair_count=20, cluster_count=60, top3_share=0.2, max_clusters_per_pair=9)
        self.assertEqual(code, "C")

    def test_c_when_same_pair_splinters(self):
        """件对少但同一件对碎成很多簇（反复分离）也要进 C，不能被簇总数骗过。"""
        code, _ = SC._verdict(pair_count=2, cluster_count=12, top3_share=0.9, max_clusters_per_pair=9)
        self.assertEqual(code, "C")

    def test_none_when_empty(self):
        self.assertEqual(SC._verdict(0, 0, 0.0, 0)[0], "NONE")


if __name__ == "__main__":
    unittest.main(verbosity=2)