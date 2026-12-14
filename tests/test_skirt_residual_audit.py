"""test_skirt_residual_audit.py — 归属审计的自洽钉子

钉什么：
    ① 三套规则各自计数 = 采样点数；
    ② 「30/32 在 2 号列」必须同时报出权重规则的 31/32 在 1 号列 —— 只报一个是错的；
    ③ 持续性：峰值点数有连续平台，不许当单帧噪声；
    ④ 深度分布有序 max > p90 > median > min。
"""
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
DOC = json.loads((HERE / "baselines" / "skirt_residual_audit.json").read_text(encoding="utf-8"))


class Arithmetic(unittest.TestCase):
    def test_rules_sum_to_sample(self):
        n = DOC["attribution"]["sample_points"] if "sample_points" in DOC["attribution"] else DOC["headline"]["sample_points"]
        for k in ("rule_geometry", "rule_weight", "rule_sector"):
            self.assertEqual(sum(DOC["attribution"][k].values()), n, k)

    def test_rules_disagree_and_that_is_the_finding(self):
        a = DOC["attribution"]
        self.assertEqual(a["rule_geometry"]["2"], 30)
        self.assertEqual(a["rule_sector"]["2"], 30)
        self.assertEqual(a["rule_weight"]["1"], 31)
        self.assertEqual(a["agree_all_three"], 2)
        self.assertEqual(a["disagree_pairs"], ["2|1|2"])
        self.assertIn("不能", DOC["answer"])

    def test_seam_and_gap_numbers(self):
        geo = DOC["geometry"]
        self.assertEqual(geo["columns"]["0"]["azimuth_deg"], 0.0)
        self.assertAlmostEqual(geo["column_rest_spacing_mm"]["1-2"], 115.5, places=1)
        self.assertIn("89mm", geo["leg_width_mm_note"])
        self.assertGreaterEqual(geo["residual_azimuth_in_col2_sector"], 6)
        self.assertLess(geo["residual_azimuth_in_col2_sector"], geo["residual_azimuth_sample"])


class Persistence(unittest.TestCase):
    def test_plateau_is_persistent(self):
        p = DOC["persistence"]
        self.assertEqual(p["peak_points"], 32)
        self.assertGreaterEqual(p["plateau_len"], 15)
        self.assertEqual(p["plateau_frames"], [34, 52])

    def test_depth_distribution_ordered(self):
        d = DOC["depth_distribution"]
        self.assertGreater(d["max"], d["p90"])
        self.assertGreater(d["p90"], d["median"])
        self.assertGreater(d["median"], d["min"])
        self.assertLess(d["max"], 17.0)

    def test_no_threshold_conclusion(self):
        self.assertIn("不判合格，不给阈值", DOC["not_concluded"])
