"""EventTruthAudit P1：v2 冻结 / 资格规则独立性 / 膝部分母 / 聚类审计。"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_event_eligibility as EL  # noqa: E402
import skirt_event_identity as EID  # noqa: E402

BASE = ROOT / "baselines"
RESEARCH = ROOT / "research"


class FrozenV2(unittest.TestCase):
    def setUp(self):
        self.v1 = json.loads((BASE / "skirt_truth_classification_frozen_knee_v1.json").read_text())
        self.v2 = json.loads((BASE / "skirt_truth_classification_knee_v2_frozen.json").read_text())

    def test_v1_untouched(self):
        self.assertEqual(self.v1["status"], "FROZEN")
        self.assertEqual(self.v1["counts"]["surface_crossing"], 5)
        for p in self.v1["points"]:
            self.assertIs(p["truth_tags"]["surface_crossing"], True)

    def test_v2_frozen_supersedes(self):
        self.assertEqual(self.v2["status"], "FROZEN")
        self.assertEqual(self.v2["supersedes"], self.v1["revision"])
        self.assertEqual(self.v2["revision_record"]["v1_revision"], self.v1["revision"])

    def test_v2_tags_identity_preserved(self):
        a = {p["sample_id"]: p for p in self.v1["points"]}
        for p in self.v2["points"]:
            self.assertIn(p["sample_id"], a)
            self.assertIsNone(p["truth_tags"]["surface_crossing"])
            self.assertIs(p["truth_tags"]["deep_interior"], True)
            self.assertEqual(p["world_position"], a[p["sample_id"]]["world_position"])
            self.assertEqual(p["inside_depth_mm"], a[p["sample_id"]]["inside_depth_mm"])

    def test_change_class_is_semantic(self):
        rec = self.v2["revision_record"]
        self.assertEqual(rec["change_class"], "EVIDENCE_SEMANTICS_REVISION")
        self.assertTrue(rec["not_a_geometry_change"])
        self.assertTrue(rec["not_a_deep_truth_revocation"])

    def test_tri_state_distinct(self):
        got = json.loads(json.dumps({"none": None, "false": False, "true": True}))
        self.assertIsNone(got["none"])
        self.assertIs(got["false"], False)
        self.assertIs(got["true"], True)
        self.assertNotEqual(got["none"], got["false"])


class Eligibility(unittest.TestCase):
    def setUp(self):
        self.ev = json.loads((BASE / "skirt_surface_events_card2_flex50L_f30.json").read_text())
        self.res = json.loads((BASE / "skirt_event_eligibility_card2_flex50L_f30.json").read_text())

    def test_rule_revision_matches_config(self):
        self.assertEqual(self.res["rule_revision"], EL.rule_revision())

    def test_rule_does_not_take_proxy_input(self):
        import inspect
        params = list(inspect.signature(EL.classify_events).parameters)
        self.assertEqual(params, ["events_doc", "doc"])

    def test_counts_and_no_unclassified_dropped(self):
        c = self.res["counts"]
        self.assertEqual(sum(c.values()), 62)
        self.assertEqual(c["ELIGIBLE"] + c["OUT_OF_SCOPE"] + c["UNCLASSIFIED"], 62)

    def test_eligible_ids_listed(self):
        self.assertEqual(len(self.res["eligible_event_ids"]), self.res["counts"]["ELIGIBLE"])

    def test_classification_stable_for_same_events(self):
        again = EL.classify_events(self.ev)
        self.assertEqual([r["eligibility_status"] for r in again["events"]],
                         [r["eligibility_status"] for r in self.res["events"]])


class KneeMetrics(unittest.TestCase):
    def setUp(self):
        self.m = json.loads((RESEARCH / "skirt_event_metrics_card2_flex50L_f30.json").read_text())

    def test_denominator_is_eligible_only(self):
        for f in self.m["families"].values():
            self.assertEqual(f["knee_eligible_events"], 29)
            self.assertEqual(f["knee_eligible_events"] + f["out_of_scope_events"]
                             + f["unclassified_events"], 62)

    def test_precision_not_established(self):
        for f in self.m["families"].values():
            self.assertEqual(f["precision"], "NOT_ESTABLISHED")

    def test_tolerance_sensitivity_reported(self):
        for f in self.m["families"].values():
            self.assertEqual(sorted(f["tolerance_sensitivity_knee"]), ["10mm", "20mm", "5mm"])

    def test_recall_uses_eligible_hits(self):
        for f in self.m["families"].values():
            if f["knee_event_recall"] is not None:
                self.assertAlmostEqual(f["knee_event_recall"],
                                       round(f["knee_hits"] / f["knee_eligible_events"], 4))


class ClusterAudit(unittest.TestCase):
    def setUp(self):
        self.a = json.loads((RESEARCH / "skirt_event_cluster_audit_card2_flex50L_f30.json").read_text())

    def test_ids_recomputable_offline(self):
        self.assertTrue(self.a["identity"]["all_ids_recomputable_offline"])
        self.assertEqual(self.a["identity"]["recomputed_mismatch"], 0)

    def test_on_surface(self):
        self.assertTrue(self.a["on_surface"]["all_on_body_surface"])

    def test_compression_not_proof(self):
        self.assertTrue(self.a["compression"]["compression_is_not_correctness"])
        self.assertGreater(self.a["compression"]["raw_intersections"], self.a["compression"]["events"])

    def test_member_mapping_kept(self):
        ev = json.loads((BASE / "skirt_surface_events_card2_flex50L_f30.json").read_text())
        total = sum(len(e["member_event_ids"]) for e in ev["points"])
        self.assertEqual(total, ev["raw_intersections"])


if __name__ == "__main__":
    unittest.main()
