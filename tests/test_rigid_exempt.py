# -*- coding: utf-8 -*-
"""test_rigid_exempt.py — G6r 远端骨豁免（鞋袜整件刚不是缺陷）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from bind import bind_gate as BG    # noqa: E402


class Distal(unittest.TestCase):
    def test_drops_foot_and_shin_parts(self):
        rows = [("shoe", 12, 12), ("sock", 40, 40), ("skirt", 300, 400)]
        bones = {"shoe": "DEF-foot.L", "sock": "DEF-shin.R.001", "skirt": "DEF-hips"}
        self.assertEqual([r[0] for r in BG.exempt_distal(rows, bones)], ["skirt"])

    def test_keeps_unknown_bone(self):
        rows = [("x", 10, 10)]
        self.assertEqual(len(BG.exempt_distal(rows, {})), 1)

    def test_prefix_must_be_bone_not_substring(self):
        # DEF-footwear 不是 DEF-foot 的骨名变体，按前缀匹配规则会被当成 foot——
        # 这条钉住"我们只认同族名"，若将来出现同名族要在 tags 里显式登记。
        rows = [("p", 10, 10)]
        self.assertEqual(BG.exempt_distal(rows, {"p": "DEF-footwear"}), [])


class HeadExempt(unittest.TestCase):
    def test_drops_head_locked_parts_and_keeps_rest(self):
        # 莲 103 分件：头发/五官整件随 DEF-spine.006 是解剖正确，不进刚体缺陷口径；
        # 小配件（躯干小件）和混合件仍保留。
        rows = [("hair", 4098, 4098), ("face", 300, 300), ("button", 20, 20), ("sleeve", 100, 120)]
        bones = {"hair": "DEF-spine.006", "face": "DEF-head", "button": "DEF-spine.001",
                 "sleeve": "DEF-upper_arm.L"}
        rest, ex = BG.exempt_head(rows, bones)
        self.assertEqual([r[0] for r in rest], ["button", "sleeve"])
        self.assertEqual([r[0] for r in ex], ["hair", "face"])
        # 守恒：不丢件、不丢顶点
        self.assertEqual(sum(r[2] for r in rest) + sum(r[2] for r in ex), sum(r[2] for r in rows))

    def test_mixed_arms_and_neck_are_head(self):
        self.assertTrue(BG.head_locked_bone("DEF-neck"))
        self.assertTrue(BG.head_locked_bone("DEF-spine.006"))
        self.assertFalse(BG.head_locked_bone("DEF-spine.004"))
        self.assertFalse(BG.head_locked_bone("DEF-hand.R"))


class AccessoryScale(unittest.TestCase):
    def test_splits_only_small_bbox_parts_and_conserves(self):
        # 莲实测：23 件配件最大边 0.003–0.120H；长裙/衣片远大于 0.15H。
        rows = [("button", 20, 20), ("bow", 63, 63), ("dress", 100, 300), ("sleeve", 50, 120),
                ("soft_tiny", 0, 20)]   # 小尺寸但非刚体（多骨），不在拆分范围
        ext = {"button": 0.01, "bow": 0.10, "dress": 0.45, "sleeve": 0.22, "soft_tiny": 0.05}
        rest, acc = BG.split_rigid_accessories(rows, ext, 1.0, 0.15)
        self.assertEqual([r[0] for r in rest], ["dress", "sleeve", "soft_tiny"])
        self.assertEqual([r[0] for r in acc], ["button", "bow"])
        self.assertEqual(sum(r[2] for r in rest) + sum(r[2] for r in acc),
                         sum(r[2] for r in rows))

    def test_disabled_or_unknown_extent_is_not_exempt(self):
        rows = [("button", 20, 20), ("mystery", 10, 10)]
        rest, acc = BG.split_rigid_accessories(rows, {"button": 0.01}, 1.0, 0.0)
        self.assertEqual(len(rest), 2)
        self.assertEqual(acc, [])
        rest2, acc2 = BG.split_rigid_accessories(rows, {"button": 0.01}, 1.0, 0.15)
        self.assertEqual([r[0] for r in acc2], ["button"])   # 缺 extents 的件不放行
        self.assertEqual([r[0] for r in rest2], ["mystery"])
        self.assertEqual(BG.split_rigid_accessories(rows, {"button": 0.01}, 0.0, 0.15)[1], [])


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
