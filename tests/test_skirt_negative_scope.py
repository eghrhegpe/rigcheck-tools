"""NegativeSampleScopeAudit P0：负样本资格规则独立、身份可离线复算、权重先冻结、分母一致。"""
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

BASE = ROOT / "baselines"
RESEARCH = ROOT / "research"
CFG = ROOT / "configs" / "skirt_negative_scope.json"


class FrozenRule(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(CFG.read_text(encoding="utf-8"))
        self.neg = json.loads((BASE / "skirt_negative_scope_card2_flex50L_f30.json").read_text())

    def test_rule_frozen(self):
        self.assertEqual(self.cfg["status"], "FROZEN")

    def test_rule_revision_matches(self):
        payload = {k: self.cfg[k] for k in ("positive_thresh_mm", "margin_mm", "cell_mm",
                                            "sampling", "dedup", "weights", "classes")}
        s = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.assertEqual(hashlib.sha256(s.encode()).hexdigest()[:16], self.neg["rule_revision"])

    def test_rule_does_not_use_event_proximity(self):
        src = (ROOT / "skirt" / "skirt_negatives_v2.py").read_text(encoding="utf-8").lower()
        for banned in ("exclusion", "truth", "event_id", "capsule", "radius"):
            self.assertNotIn(banned, src, banned)

    def test_weights_frozen_before_results(self):
        self.assertTrue(self.cfg["independence"]["weights_frozen_before_proxy_results"])

    def test_classes_cover_everything(self):
        c = self.neg["counts_raw"]
        self.assertEqual(sum(c.values()), self.neg["sampling"]["raw_vertices"])
        self.assertEqual(set(c), {"CONFIRMED_NEGATIVE", "NEAR_SURFACE_UNCERTAIN", "CONFIRMED_POSITIVE"})


class IdentityAndSampling(unittest.TestCase):
    def setUp(self):
        self.neg = json.loads((BASE / "skirt_negative_scope_card2_flex50L_f30.json").read_text())

    def test_sample_ids_recomputable(self):
        for s in self.neg["samples"][:200]:
            want = "m%s|t%s|v:%s|r:%s" % (s["mesh_id"], s["topology_id"],
                                          s["sample_id"].split("|")[2].split(":")[1], s["anatomical_region"])
            self.assertEqual(s["sample_id"], want)

    def test_cell_dedup_shrinks(self):
        self.assertLess(self.neg["sampling"]["cells_kept"], self.neg["sampling"]["raw_vertices"])
        self.assertEqual(self.neg["sampling"]["dedup"], "CELL_GRID_GREEDY_BY_MIN_VERTEX_ID")

    def test_area_weight_recorded(self):
        self.assertTrue(all("area_mm2" in s and s["area_mm2"] >= 0 for s in self.neg["samples"]))

    def test_region_counts_sum_to_negatives(self):
        dedup = self.neg["counts_dedup"]["CONFIRMED_NEGATIVE"]
        self.assertEqual(sum(self.neg["region_counts_dedup"].values()), dedup)


class EvalDiscipline(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((RESEARCH / "skirt_negative_scope_eval_card2_flex50L_f30.json").read_text())

    def test_same_denominator_for_all(self):
        dens = {v["negatives"] for v in self.doc["families"].values()}
        self.assertEqual(len(dens), 1)

    def test_uncertain_not_in_denominator(self):
        dens = list(self.doc["families"].values())[0]["negatives"]
        self.assertEqual(dens, self.doc["negatives"]["confirmed_negative_dedup"])
        self.assertGreater(self.doc["negatives"]["near_surface_uncertain_dedup"], 0)

    def test_marked_diagnostic_only(self):
        self.assertEqual(self.doc["status"], "DIAGNOSTIC_ONLY")
        self.assertTrue(self.doc["why_diagnostic_only"])

    def test_three_rate_flavours(self):
        for v in self.doc["families"].values():
            for k in ("rate_micro", "rate_macro_region", "rate_area_weighted"):
                self.assertIsNotNone(v[k])

    def test_regions_and_sides_reported(self):
        for v in self.doc["families"].values():
            self.assertEqual(set(v["by_region"]), {"waist", "hip", "thigh", "knee"})
            self.assertEqual(set(v["by_side"]), {"RIGHT", "LEFT"})

    def test_capsule_over_coverage_documented(self):
        cap = self.doc["families"]["posed_capsules"]
        self.assertGreater(cap["rate_micro"], 0.1)


if __name__ == "__main__":
    unittest.main()
