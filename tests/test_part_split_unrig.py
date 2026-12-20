# -*- coding: utf-8 -*-
"""test_part_split_unrig.py — 无骨架拆件的判据钉住（ADR-009 落地项 2）

两段：
  1. 现状快照：没有骨架时 `zone_of("")` 只能落 `other`（这是旧行为，先钉住，防止改坏）；
  2. 新分支：`geo_zone` 只看高度带 + 中线判部位，输出必须是 weight_rebind 认识的 zone 名
     （head / cloth_top / cloth_long / arm / hand / leg / foot / hair_long），不许空串。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.part import part_split as p    # noqa: E402

H = 1.0


class LegacySnapshotTest(unittest.TestCase):
    """现状：骨名为空 → other。无骨架输入以前只能走到 here。"""

    def test_empty_bone_is_other(self):
        self.assertEqual(p.zone_of("", 0.4, 0.6, H), "other")

    def test_unmeasured_head_gap_serializes_as_null(self):
        import json
        self.assertEqual(
            json.dumps({"head_gap_mm": p._head_gap_readout_mm(float("inf"))}, allow_nan=False),
            '{"head_gap_mm": null}',
        )
        self.assertEqual(p._head_gap_readout_mm(0.01234), 12.3)
        self.assertEqual(p._head_gap_readout_mm(0.0), 0.0)

    def test_geo_zone_exists(self):
        self.assertTrue(hasattr(p, "geo_zone"), "无骨架分支未落地：缺 geo_zone")


class GeoZoneTest(unittest.TestCase):
    def test_head_by_height(self):
        self.assertEqual(p.geo_zone(0.85, 0.97, 0.0), "head")

    def test_arm_by_midline(self):
        self.assertEqual(p.geo_zone(0.68, 0.78, 0.20), "arm")

    def test_hand_near_wrist(self):
        self.assertEqual(p.geo_zone(0.34, 0.44, 0.30), "hand")

    def test_wide_sleeve_up_high_is_arm_not_hand(self):
        # 大袖在肩高、跨度大 → 归 arm（白名单含肩/上臂/前臂），否则抬手从手腕转
        self.assertEqual(p.geo_zone(0.68, 0.78, 0.32), "arm")

    def test_cloth_top_center(self):
        self.assertEqual(p.geo_zone(0.58, 0.80, 0.02), "cloth_top")

    def test_skirt_is_cloth_long(self):
        self.assertEqual(p.geo_zone(0.40, 0.62, 0.0), "cloth_long")

    def test_leg_and_foot(self):
        self.assertEqual(p.geo_zone(0.10, 0.45, 0.04), "leg")
        self.assertEqual(p.geo_zone(0.00, 0.06, 0.04), "foot")

    def test_long_span_hair_reaches_head(self):
        self.assertEqual(p.geo_zone(0.30, 0.90, 0.05), "hair_long")

    def test_long_span_without_head_is_cloth(self):
        self.assertEqual(p.geo_zone(0.03, 0.60, 0.02), "cloth_long")

    def test_skirt_panel_by_radius(self):
        # 裙片：中高在腿上段但 r90 到 0.15H（围一圈的筒）→ 必须归 cloth_long
        self.assertEqual(p.geo_zone(0.18, 0.42, 0.10, r90_rel=0.15), "cloth_long")

    def test_leg_by_radius_stays_leg(self):
        # 腿：贴着轴（r90 0.05H）→ 仍然是 leg，不许被裙规则吞掉
        self.assertEqual(p.geo_zone(0.18, 0.42, 0.06, r90_rel=0.05), "leg")

    def test_feet_not_swallowed_by_skirt_rule(self):
        self.assertEqual(p.geo_zone(0.00, 0.05, 0.06, r90_rel=0.15), "foot")

    def test_long_skirt_detected(self):
        self.assertTrue(p.is_long_skirt(0.50, 0.10, 0.16, 360))

    def test_short_skirt_rejected(self):
        self.assertFalse(p.is_long_skirt(0.20, 0.30, 0.16, 360))

    def test_ribbon_rejected_no_ring(self):
        self.assertFalse(p.is_long_skirt(0.50, 0.10, 0.03, 40))

    def test_waist_root_absorbs_tassel(self):
        self.assertTrue(p.waist_attachment(0.52, 0.12, 0.22))

    def test_shoulder_root_stays_arm(self):
        self.assertFalse(p.waist_attachment(0.80, 0.18, 0.30))

    def test_hand_at_hip_off_axis_stays(self):
        self.assertFalse(p.waist_attachment(0.46, 0.29, 0.16))

    def test_ornament_inside_skirt_box(self):
        box = (0.0, 0.20, -0.10, 0.10, 0.10, 0.52)
        self.assertEqual(p.ornament_target("hand", (0.10, 0.0, 0.40), 0.20, box),
                         "cloth_long")

    def test_sleeve_outside_skirt_box_stays_arm(self):
        box = (0.0, 0.20, -0.10, 0.10, 0.10, 0.52)
        self.assertEqual(p.ornament_target("arm", (0.28, 0.0, 0.62), 0.30, box), "arm")

    def test_short_fragment_stays(self):
        box = (0.0, 0.20, -0.10, 0.10, 0.10, 0.52)
        self.assertEqual(p.ornament_target("hand", (0.10, 0.0, 0.40), 0.05, box), "hand")

    def test_never_empty_or_other(self):
        for args in [(0.0, 0.03, 0.0), (0.2, 0.3, -0.02), (0.9, 0.95, 0.0)]:
            z = p.geo_zone(*args)
            self.assertIn(z, {"head", "cloth_top", "cloth_long", "arm", "hand",
                              "leg", "foot", "hair_long"}, args)

    def test_whole_body_single_shell_is_detected(self):
        """混元整模（单连通壳，z 0–1、占 100% 顶点）不是部件，必须 拒跑 而不是判 hair_long。"""
        self.assertTrue(p.is_whole_body_shell(0.0, 1.0, 1.0))
        self.assertTrue(p.is_whole_body_shell(0.05, 0.95, 0.72))

    def test_long_hair_is_not_whole_body(self):
        """负控：丛雨/芦花长发底边在 0.30 左右，不许被整模判据吞掉。"""
        self.assertFalse(p.is_whole_body_shell(0.30, 0.98, 0.12))
        self.assertFalse(p.is_whole_body_shell(0.299, 0.808, 0.15))

    def test_long_skirt_and_dress_are_not_whole_body(self):
        # 长裙只到 0.60（顶不够高）；及地连衣裙即便顶到 0.93，顶点占比 0.2 也远不到大头
        self.assertFalse(p.is_whole_body_shell(0.03, 0.60, 0.30))
        self.assertFalse(p.is_whole_body_shell(0.02, 0.93, 0.20))


if __name__ == "__main__":
    unittest.main()
