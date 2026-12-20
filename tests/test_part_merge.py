# -*- coding: utf-8 -*-
"""test_part_merge.py — 拆件「按 zone 合并」与 G5 骨长闸的纯判据

背景（2026-12-06）：`partsplit` 把 G1 从全红拉成全绿，但拆出 428 件——
G1 只看「最大件 ≤40%」，过拆永远满足，闸门从「抓假绿」退化成「无意义通过」。
所以按 zone 合并成 ~9 件语义件；这里钉三件事：
  1. 合并键：带侧别的 zone 不合并左右（arm_L 和 arm_R 是两件）；
  2. 六件实测的 zone 分布复算，件数落在 8–20（不回到 1 件，也不留 400 件）；
  3. G5 只报不判死：肩/胸/髋这 6 根废骨必须被点出来，正常短骨不被误报。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from bind import bind_gate    # noqa: E402
from tools.part import part_split    # noqa: E402


class MergeKeyTest(unittest.TestCase):
    def test_side_kept_apart(self):
        self.assertEqual(part_split.merge_key({"zone": "arm", "side": "L"}), "arm_L")
        self.assertEqual(part_split.merge_key({"zone": "arm", "side": "R"}), "arm_R")

    def test_side_zones(self):
        # cloth_long 已从「带侧别」移出（2026-12-08）：裙子是一条筒，按中线切成两件
        # 后各吃自己那侧大腿，抬腿时中线直接裂开（card1 抬腿 25° 实测可见缝）。
        for z in ("hair_long", "hand", "leg", "foot", "arm"):
            self.assertEqual(part_split.merge_key({"zone": z, "side": "L"}), z + "_L")

    def test_skirt_merged_across_sides(self):
        self.assertEqual(part_split.merge_key({"zone": "cloth_long", "side": "L"}), "cloth_long")
        self.assertEqual(part_split.merge_key({"zone": "cloth_long", "side": "R"}), "cloth_long")

    def test_center_zones(self):
        self.assertEqual(part_split.merge_key({"zone": "head", "side": "L"}), "head")
        self.assertEqual(part_split.merge_key({"zone": "cloth_top", "side": "R"}), "cloth_top")

    def test_real_distribution_collapses(self):
        """六件实测件数 157~434，合并后必须 8~20；否则「语义件」是假话。"""
        real = {
            "jindoufu": {"arm": 2, "body": 1, "cloth_long": 2, "cloth_top": 1, "foot": 2,
                         "hair_long": 2, "hand": 2, "head": 1, "leg": 2},
            "ninja": {"arm": 2, "body": 1, "cloth_top": 1, "foot": 2, "hair_long": 2,
                      "hand": 2, "head": 1, "leg": 2},
        }
        for name, by_zone in real.items():
            keys = set()
            for z, n in by_zone.items():
                for i in range(n):
                    keys.add(part_split.merge_key(
                        {"zone": z, "side": "L" if i % 2 else "R"}))
            self.assertTrue(8 <= len(keys) <= 20, (name, len(keys), sorted(keys)))


class SuspectBonesTest(unittest.TestCase):
    LENGTHS = [("DEF-shoulder.L", 0.74), ("DEF-shoulder.R", 0.74),
               ("DEF-breast.L", 0.69), ("DEF-breast.R", 0.69),
               ("DEF-pelvis.L", 0.54), ("DEF-pelvis.R", 0.54),
               ("DEF-upper_arm.L", 0.28), ("DEF-spine.006", 0.12)]

    def test_flags_six_waste_bones(self):
        got = bind_gate.suspect_bones(self.LENGTHS, 1.0, 0.35)
        self.assertEqual([n for n, _ in got][:2], ["DEF-shoulder.L", "DEF-shoulder.R"])
        self.assertEqual(len(got), 6)
        self.assertTrue(all(r > 0.35 for _, r in got))

    def test_short_bones_not_flagged(self):
        got = bind_gate.suspect_bones([("DEF-upper_arm.L", 0.28)], 1.0, 0.35)
        self.assertEqual(got, [])

    def test_zero_height_safe(self):
        self.assertEqual(bind_gate.suspect_bones([("a", 1.0)], 0.0), [])


if __name__ == "__main__":
    unittest.main()
