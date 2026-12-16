"""第十三轮 P0：真值语义五条验收约束（用户裁决逐条对应）。"""
import inspect
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_truth_tags as T  # noqa: E402

BASE = ROOT / "baselines"


def rec(depth, edges, quality="OK", sid="m|t|v:1|r:knee"):
    return {"sample_id": sid, "region": "knee", "inside_depth_mm": depth,
            "crossing_edges": edges, "local_surface_quality": quality}


class TruthSemanticsRules(unittest.TestCase):
    def test_deep_point_not_auto_excluded(self):
        r = rec(depth=89.7, edges=0)
        tags = T.classify(r)
        self.assertTrue(tags["deep_interior"])
        self.assertFalse(tags["surface_crossing"])   # 没证据就不给 True
        d = T.denominators([r])
        self.assertEqual(d["deep_interior_denominator"], 1)
        self.assertEqual(d["all_points"], 1)         # 没被删掉

    def test_no_crossing_evidence_never_auto_surface_crossing(self):
        for edges in (0, None):
            self.assertIsNot(T.classify(rec(20.0, edges))["surface_crossing"], True)

    def test_unclassified_not_in_any_confirmed_denominator(self):
        r = rec(depth=None, edges=0, quality="BOUNDARY_OR_NONMANIFOLD_NEARBY")
        tags = T.classify(r)
        self.assertIsNone(tags["surface_crossing"])
        self.assertIsNone(tags["deep_interior"])
        d = T.denominators([r])
        self.assertEqual(d["unclassified"], 1)
        self.assertEqual(d["surface_crossing_denominator"], 0)
        self.assertEqual(d["deep_interior_denominator"], 0)

    def test_same_point_can_be_both(self):
        r = rec(depth=85.0, edges=12)
        tags = T.classify(r)
        self.assertTrue(tags["surface_crossing"] and tags["deep_interior"])
        d = T.denominators([r])
        self.assertEqual(d["both"], 1)
        self.assertEqual(d["surface_crossing_denominator"], 1)
        self.assertEqual(d["deep_interior_denominator"], 1)

    def test_classification_independent_of_proxy_radius(self):
        # 分类只吃真值证据：签名里不许出现 radius/spec/proxy
        params = set(inspect.signature(T.classify).parameters)
        self.assertEqual(params, {"rec", "deep_mm"})
        a = T.classify(rec(85.0, 3))
        b = T.classify(rec(85.0, 3))
        self.assertEqual(a, b)


class AuditEvidence(unittest.TestCase):
    def setUp(self):
        self.audit = json.loads((BASE / "skirt_truth_semantics_knee_card2_flex50L_f30.json")
                               .read_text(encoding="utf-8"))
        self.report = json.loads((BASE / "skirt_truth_semantics_report_knee_card2_flex50L_f30.json")
                                .read_text(encoding="utf-8"))

    def test_depth_consistent_with_truth_pipeline(self):
        self.assertLessEqual(self.audit["depth_consistency"]["max_abs_delta_mm"], 0.01)

    def test_all_five_points_both_tags(self):
        self.assertEqual(self.audit["counts"]["points"], 5)
        self.assertEqual(self.audit["counts"]["surface_crossing_true"], 5)
        self.assertEqual(self.audit["counts"]["deep_interior_true"], 5)

    def test_deep_recall_is_unsupported_not_zero(self):
        self.assertEqual(self.report["recall_deep"], "UNSUPPORTED_CAPABILITY")
        self.assertIsNot(self.report["recall_deep"], 0)
        self.assertTrue(self.report["formal_recall_untouched"])

    def test_report_does_not_change_formal_denominator(self):
        self.assertEqual(self.report["recall_surface"], 0.0)
        self.assertEqual(self.report["recall_surface_detail"]["denominator"], 5)


if __name__ == "__main__":
    unittest.main()
