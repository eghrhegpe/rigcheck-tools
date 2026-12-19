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
from si import si_cluster as SC   # noqa: E402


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


class ShellAggregationTest(unittest.TestCase):
    """两套壳口径（2026-12-15 实测教训）。

    v3 的 #18 在「只算身体」口径里是 1 簇 44 对、看着最好修；
    实际外推 2 mm 后与头发 #11 新生成 2 对、最深 21.5 mm——身体口径里**根本看不见**。
    所以聚合必须同时给「只算身体」与「全伙伴」两列，排批看后者。
    """

    def _parts(self):
        # 0 身体最大件；1/2/3 三个外来壳
        return [
            dict(faces=1000, bbox=[0, 0, 0.0, 1.0]),
            dict(faces=300, bbox=[0, 0, 0.8, 0.9]),
            dict(faces=200, bbox=[0, 0, 0.8, 0.9]),
            dict(faces=100, bbox=[0, 0, 0.4, 0.5]),
        ]

    def _clusters(self):
        return [
            dict(part_ids=[0, 1], raw_pairs=10, depth_max=12.0, band="头/发饰"),
            dict(part_ids=[0, 2], raw_pairs=5, depth_max=8.0, band="头/发饰"),
            dict(part_ids=[2, 3], raw_pairs=7, depth_max=6.0, band="腰腹/裙"),  # 不碰身体
        ]

    def test_body_only_column_ignores_non_body_pairs(self):
        rows, buckets, buckets_all = SC.aggregate_shells(self._clusters(), self._parts(), 0)
        by = {r["part"]: r for r in rows}
        self.assertEqual(by[1]["pairs"], 10)
        self.assertEqual(by[1]["pairs_all"], 10)
        self.assertEqual(by[2]["pairs"], 5)              # 只算身体
        self.assertEqual(by[2]["pairs_all"], 12)         # 5 + 7（还有一笔是 2×3）
        self.assertEqual(by[3]["pairs"], 0)              # 不碰身体 → 身体口径 0
        self.assertEqual(by[3]["pairs_all"], 7)

    def test_shell_without_body_contact_still_listed(self):
        rows, buckets, buckets_all = SC.aggregate_shells(self._clusters(), self._parts(), 0)
        self.assertIn(3, [r["part"] for r in rows])      # 不能因为不碰身体就消失
        self.assertEqual(buckets["1 簇"]["shells"], 2)    # 身体口径：1、2 号壳各 1 簇
        self.assertEqual(buckets["0 簇"]["shells"], 1)    # 3 号壳不碰身体，单列一档
        self.assertEqual(buckets_all["1 簇"]["shells"], 2)  # 全伙伴：2 号壳有 2 簇
        self.assertEqual(buckets_all["2–4 簇"]["shells"], 1)

    def test_partners_listed_for_each_shell(self):
        rows, _, _ = SC.aggregate_shells(self._clusters(), self._parts(), 0)
        by = {r["part"]: r for r in rows}
        self.assertEqual(by[2]["partners"], [0, 3])
        self.assertEqual(by[2]["partner_count"], 2)
        self.assertEqual(by[3]["partners"], [2])

    def test_body_itself_not_a_repair_unit(self):
        rows, _, _ = SC.aggregate_shells(self._clusters(), self._parts(), 0)
        self.assertNotIn(0, [r["part"] for r in rows])


if __name__ == "__main__":
    unittest.main(verbosity=2)