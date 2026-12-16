"""EventTruthAudit P0：事件身份/一致性/半径无关/Precision 口径。"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_event_identity as EID  # noqa: E402

BASE = ROOT / "baselines"
RESEARCH = ROOT / "research"


class EventIdentity(unittest.TestCase):
    def setUp(self):
        self.ev = json.loads((BASE / "skirt_surface_events_card2_flex50L_f30.json")
                            .read_text(encoding="utf-8"))

    def test_revision_stable_for_params(self):
        h1 = EID.algorithm_revision(100000.0, 200.0, EID.EVENT_DEDUP_MM)
        self.assertEqual(h1, self.ev["algorithm_revision"])

    def test_event_ids_unique(self):
        ids = [e["event_id"] for e in self.ev["points"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), self.ev["event_count"])

    def test_events_lie_on_body_surface(self):
        worst = max(e["on_surface_distance_mm"] for e in self.ev["points"])
        self.assertLess(worst, 0.01)

    def test_dedup_actually_merged(self):
        self.assertGreater(self.ev["raw_intersections"], self.ev["event_count"])
        self.assertGreater(sum(len(e["member_event_ids"]) for e in self.ev["points"]),
                           self.ev["event_count"])

    def test_deep_points_have_no_event_within_80mm(self):
        for l in self.ev["deep_sample_linkage"]:
            self.assertEqual(l["events_within_80mm"], 0)
            self.assertGreater(l["nearest_event_mm"], 80.0)

    def test_extraction_does_not_read_proxy_spec(self):
        src = (ROOT / "skirt" / "skirt_event_truth.py").read_text(encoding="utf-8").lower()
        self.assertNotIn("radius", src)          # 事件提取不读代理半径
        self.assertNotIn("proxy_spec", src)      # 也不读代理规格


class EventEvalRules(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((RESEARCH / "skirt_event_eval_card2_flex50L_f30.json")
                             .read_text(encoding="utf-8"))

    def test_metrics_are_separate(self):
        for r in self.doc["families"].values():
            for k in ("event_recall", "event_miss_count", "event_false_positive_by_region",
                      "event_precision", "deep_penetration_count", "deep_recall"):
                self.assertIn(k, r)

    def test_deep_recall_unsupported(self):
        for r in self.doc["families"].values():
            self.assertEqual(r["deep_recall"], "UNSUPPORTED_CAPABILITY")

    def test_tolerance_sensitivity_kept_not_picked(self):
        for r in self.doc["families"].values():
            self.assertEqual(sorted(r["tolerance_sensitivity_hits"]), ["10mm", "20mm", "5mm"])
        self.assertEqual(self.doc["tol_mm"], 10.0)
        self.assertTrue(self.doc["tol_declared_not_fitted"])

    def test_event_count_matches_source(self):
        self.assertEqual(self.doc["events"]["count"], 62)


class ProposedRevision(unittest.TestCase):
    def test_v1_untouched_and_v2_only_proposed(self):
        v1 = json.loads((BASE / "skirt_truth_classification_frozen_knee_v1.json")
                        .read_text(encoding="utf-8"))
        v2 = json.loads((BASE / "skirt_truth_classification_knee_v2_proposed.json")
                        .read_text(encoding="utf-8"))
        self.assertEqual(v1["status"], "FROZEN")
        self.assertEqual(v1["counts"]["surface_crossing"], 5)
        self.assertEqual(v2["status"], "PROPOSED")
        self.assertEqual(v2["supersedes"], v1["revision"])
        self.assertEqual(v2["counts"]["surface_crossing_none"], 5)
        for p in v2["points"]:
            self.assertTrue(p["truth_tags"]["deep_interior"])   # 深埋不被推翻
            self.assertIsNone(p["truth_tags"]["surface_crossing"])  # 也不改成 False


if __name__ == "__main__":
    unittest.main()
