"""Contract and negative controls for the diagnostic-only paired contact tool."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pose import pose_pair_delta as tool


class ContactAB(unittest.TestCase):
    def test_cap_only_limits_evidence_and_does_not_hide_churn(self):
        def hits(ids):
            return {(0, i): {"visible_rays": 2, "proxy_mm": 6.0} for i in ids}
        a, b = hits(range(30)), hits(range(15, 45))
        r = tool.compare_hits(a, b, cap=1)
        self.assertEqual((r["baseline"]["severe_visible"], r["candidate"]["severe_visible"]), (30, 30))
        self.assertEqual((r["added"]["severe_visible"], r["removed"]["severe_visible"]), (15, 15))
        self.assertEqual(len(r["added_evidence"]), 1)
        self.assertTrue(r["evidence_truncated"])
        self.assertEqual(tool.compare_hits(a, b, cap=0)["added"]["severe_visible"], 15)

    def test_distinguishes_occluded_and_severity_changes(self):
        a = {(0, 0): {"visible_rays": 1, "proxy_mm": 5}, (0, 1): {"visible_rays": 0, "proxy_mm": 6}}
        b = {(0, 0): {"visible_rays": 1, "proxy_mm": 6}, (0, 1): {"visible_rays": 3, "proxy_mm": 6}}
        r = tool.compare_hits(a, b, cap=4)
        self.assertEqual(r["added"], dict(confirmed=0, visible=1, severe=1, severe_visible=2))
        self.assertEqual(r["removed"], dict(confirmed=0, visible=0, severe=0, severe_visible=0))

    def test_geometry_negative_controls(self):
        a = np.array([[-1., -1., 0], [1., -1., 0], [0, 1., 0]])
        b = np.array([[0., -.5, -1], [0., -.5, 1], [0, .5, 0]])
        for gap in (.0, .001):
            self.assertIsNone(tool.confirm_pair(a, a+[0, 0, gap], 1e-7))
        self.assertIsNone(tool.confirm_pair(a, b+[3, 0, 0], 1e-7))
        self.assertIsNotNone(tool.confirm_pair(a, b, 1e-7))

    def test_config_refuses_duplicate_bones_and_missing_scope(self):
        p = {"pairs": {"a": ["coat", "body"]}, "poses": {"rest": [],
             "mixed": [["spine", 10, 20, 0], ["shoulder", 40, 0, 0]]}}
        self.assertEqual(tool.parse_spec(p)["poses"]["mixed"][1][0], "shoulder")
        with self.assertRaises(ValueError):
            tool.parse_spec({**p, "pairs": {}})
        with self.assertRaises(ValueError):
            tool.parse_spec({**p, "poses": {"bad": [p["poses"]["mixed"][0]]*2}})
        with self.assertRaises(ValueError):
            tool.parse_spec({**p, "poses": {"bad": [["b", float("nan"), 0, 0]]}})


if __name__ == "__main__":
    unittest.main()
