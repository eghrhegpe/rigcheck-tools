# -*- coding: utf-8 -*-
"""test_shots_compare_sheet.py — 抬头/图例语义：red 是边数、red_mm 是阈值（实测纠正）"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from shot import shot_compare_sheet as C  # noqa: E402


REP = {"blend": "/tmp/a/bind_koharu_obj8k_split.blend", "tag": "skirt_w30d16",
       "gate_mm": 9.0, "now": {"red": 9, "orange": 205, "max_mm": 22.4, "red_mm": 18.0}}


class HeaderLines(unittest.TestCase):
    def test_red_mm_is_threshold_not_count(self):
        meta, leg = C.header_lines(REP, "skirt_w30d16", "/tmp/sc_real4")
        self.assertIn("red 9 / 橙 205", meta)          # 计数
        self.assertIn(">18mm", leg)                    # 阈值 2×gate
        self.assertIn("橙 = 9–18mm", leg)
        self.assertNotIn(">9mm", leg)

    def test_asset_prefers_blend_basename_over_dir(self):
        meta, _ = C.header_lines(REP, "skirt_w30d16", "/tmp/sc_real4")
        self.assertTrue(meta.startswith("bind_koharu_obj8k_split"), meta)

    def test_threshold_falls_back_to_two_gate(self):
        rep = {k: v for k, v in REP.items() if k != "now"}
        rep["now"] = {"red": 0, "orange": 0, "max_mm": 0.0}
        _, leg = C.header_lines(rep, "t", "/tmp/x")
        self.assertIn(">18mm", leg)


if __name__ == "__main__":
    unittest.main()
