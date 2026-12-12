# -*- coding: utf-8 -*-
"""test_shot_shadow.py — 画幅口径的纯数学测试（不渲图）

钉住三件事：4:5 与 16:9 的 res 换算、legacy 的 AUTO 语义预测、判词两档。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from shot import shot_shadow as SS    # noqa: E402


class Res(unittest.TestCase):
    def test_portrait(self):
        self.assertEqual(SS.res_for("4:5", 512), (410, 512))

    def test_landscape(self):
        self.assertEqual(SS.res_for("16:9", 512), (512, 288))


class LegacyPrediction(unittest.TestCase):
    def test_upright_16x9_crops(self):
        """竖幅主体在 16:9 下：legacy AUTO 把 ortho_scale 映射到横向 → 竖向裁 ~35%。"""
        r = {"span_m": [0.657, 1.0], "aspect": "16:9", "res": [512, 288]}
        span_legacy = SS.MULT * max(0.657, 1.0)
        visible_h = span_legacy / (512 / 288)
        self.assertLess(visible_h, 1.0)
        self.assertGreater((1.0 - visible_h) / 1.0, 0.30)

    def test_lying_portrait_crops(self):
        """横躺件在 4:5 下：legacy 可见宽 = span×aspect < dx。"""
        span_legacy = SS.MULT * max(0.657, 0.362)
        visible_w = span_legacy * (410 / 512)
        self.assertLess(visible_w, 0.657)


class Verdict(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(SS.verdict({"min_margin_px": 20, "legacy_crop_pct": 0,
                                     "sensor_fit": "VERTICAL"}), "PASS")
        self.assertEqual(SS.verdict({"min_margin_px": 20, "legacy_crop_pct": 35,
                                     "sensor_fit": "VERTICAL"}), "DIFF")
        self.assertEqual(SS.verdict({"min_margin_px": 0, "legacy_crop_pct": 0,
                                     "sensor_fit": "VERTICAL"}), "FAIL")
        self.assertEqual(SS.verdict({"min_margin_px": 20, "legacy_crop_pct": 0,
                                     "sensor_fit": "AUTO"}), "FAIL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
