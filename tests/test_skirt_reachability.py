"""ProxyReachabilityAudit P0：可达域冻结、观测⊂声明、留出覆盖、资格重分配不改分母语义。"""
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BASE = ROOT / "baselines"
RESEARCH = ROOT / "research"
CFG = ROOT / "configs" / "skirt_reachability.json"


class ReachConfig(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(CFG.read_text(encoding="utf-8"))
        self.rch = json.loads((BASE / "skirt_reachability_card2.json").read_text())

    def test_frozen(self):
        self.assertEqual(self.cfg["status"], "FROZEN")
        self.assertEqual(self.rch["status"], "FROZEN")

    def test_revision_matches(self):
        s = json.dumps(self.cfg, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.assertEqual(hashlib.sha256(s.encode()).hexdigest()[:16], self.rch["rule_revision"])

    def test_two_concepts_declared(self):
        self.assertIn("OBSERVED_OCCUPANCY", self.cfg["distinction"])
        self.assertIn("DECLARED_REACHABILITY", self.cfg["distinction"])
        self.assertTrue(self.cfg["distinction"]["not_substitutable"])

    def test_identities_frozen(self):
        for k in ("geometry_identity", "skeleton_identity", "weight_identity",
                  "binding_revision", "driver_revision", "follow_config_id"):
            self.assertTrue(self.cfg["identities"][k])

    def test_envelope_explicit(self):
        env = self.cfg["declared_envelope"]
        self.assertEqual(env["motion_axes"], ["lat", "abduct"])
        self.assertEqual(env["sides"], ["L", "R"])
        self.assertEqual(env["angles_deg"], [25.0, 50.0])


class Independence(unittest.TestCase):
    def test_no_proxy_entry(self):
        raw = (ROOT / "skirt" / "skirt_reachability.py").read_text(encoding="utf-8")
        src = raw.split('"""', 2)[2].lower()  # 跳过模块 docstring，只扫代码
        for banned in ("proxy", "capsule", "radius", "event_id", "tol"):
            self.assertNotIn(banned, src, banned)

    def test_audit_no_hit_query(self):
        src = (ROOT / "skirt" / "skirt_reachability_audit.py").read_text(encoding="utf-8").lower()
        for banned in ("capsule", "patch", "radius", "hit"):
            self.assertNotIn(banned, src, banned)


class ReachSet(unittest.TestCase):
    def setUp(self):
        self.rch = json.loads((BASE / "skirt_reachability_card2.json").read_text())

    def test_holdout_pass(self):
        ho = self.rch["holdout_check"]
        self.assertEqual(ho["verdict"], "PASS")
        self.assertGreaterEqual(ho["coverage"], 0.95)
        self.assertGreater(ho["cells"], 0)

    def test_observed_inside_declared(self):
        self.assertEqual(self.rch["observed_occupancy"]["cells_not_in_reachability"], 0)
        self.assertGreater(self.rch["observed_occupancy"]["cells"], 0)

    def test_concrete_and_ring_disjoint(self):
        self.assertEqual(set(map(tuple, self.rch["concrete"])) & set(map(tuple, self.rch["ring"])), set())

    def test_observed_smaller_than_declared(self):
        self.assertLess(self.rch["observed_occupancy"]["cells"],
                        self.rch["declared_reachability"]["concrete_cells"])


class Reclassification(unittest.TestCase):
    def setUp(self):
        self.a = json.loads((RESEARCH / "skirt_reachability_audit_card2_flex50L_f30.json").read_text())

    def test_total_preserved(self):
        self.assertEqual(sum(self.a["counts"].values()), self.a["total_samples"])
        self.assertEqual(self.a["total_samples"], len(self.a["samples"]))

    def test_prior_status_kept(self):
        for r in self.a["samples"]:
            self.assertIn(r["prior_status"], ("CONFIRMED_NEGATIVE", "NEAR_SURFACE_UNCERTAIN",
                                              "CONFIRMED_POSITIVE"))

    def test_uncertain_not_in_denominator(self):
        primary = self.a["denominator"]["primary"]
        self.assertEqual(primary, self.a["counts"].get("REACHABLE_CONFIRMED_NEGATIVE", 0))
        self.assertNotIn("NEAR_SURFACE_UNCERTAIN", ("REACHABLE_CONFIRMED_NEGATIVE",))
        self.assertIn("NEAR_SURFACE_UNCERTAIN", self.a["denominator"]["excluded"])

    def test_no_family_rerun(self):
        self.assertNotIn("families", self.a)

    def test_cross_asset_not_run_with_reason(self):
        self.assertEqual(self.a["cross_asset"]["status"], "NOT_RUN")
        self.assertTrue(self.a["cross_asset"]["reason"])

    def test_decision_research_only(self):
        self.assertEqual(self.a["decision"], "RESEARCH_ONLY")


if __name__ == "__main__":
    unittest.main()
