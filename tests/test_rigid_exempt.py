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


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
