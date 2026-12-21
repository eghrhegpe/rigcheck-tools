# -*- coding: utf-8 -*-
import unittest
from tools.viewer import evidence_chain_audit as au


def _ev(verdict="FAIL CLOTH"):
    return {"schema": "pose_evidence_v1",
            "asset": {"id": "a", "dir": "角色甲", "version": {"source_file": "a.blend", "source_sha256": "a" * 64}},
            "formal": {"verdict": verdict, "is_formal_authority": True},
            "shadow": {"enabled": True, "observation_only": True, "new_class_fail": ["skin"]},
            "localization": [{"part": "outfit", "p999": 5.0}],
            "shadow_localization": [], "isolation": {"shadow_never_changes_formal_verdict": True}}


class TestEvidenceChainAudit(unittest.TestCase):
    def test_classify_missing_partial_complete(self):
        self.assertEqual(au.classify_pose_evidence(None)[0], "missing")
        self.assertEqual(au.classify_pose_evidence({"schema": "x"})[0], "missing")
        self.assertEqual(au.classify_pose_evidence({"schema": "pose_evidence_v1"})[0], "partial")
        partial = _ev(); partial["localization"] = []
        self.assertEqual(au.classify_pose_evidence(partial)[0], "partial")
        nover = _ev(); nover.pop("asset")
        self.assertEqual(au.classify_pose_evidence(nover)[0], "partial")
        self.assertIn("source_version_missing", au.classify_pose_evidence(nover)[1])
        self.assertEqual(au.classify_pose_evidence(_ev())[0], "complete")

    def test_coverage_counts_real_manifest_rows(self):
        manifest = {"assets": [
            {"asset_id": "a", "label": "角色甲-私服", "arm": "RigA", "split": "train"},
            {"asset_id": "b", "label": "角色乙-制服", "arm": "RigB", "split": "dev"},
        ]}
        cov = au.audit_coverage(manifest, {"a": _ev()})
        self.assertEqual(cov["total"], 2); self.assertEqual(cov["arms"], 2)
        self.assertEqual(cov["characters"], 2)
        self.assertEqual(cov["evidence_states"], {"complete": 1, "partial": 0, "missing": 1})
        self.assertEqual(cov["evidence_complete_rate"], 0.5)

    def test_consistency_and_unknown_not_pass(self):
        a = _ev(); b = _ev()
        self.assertTrue(au.compare_layers(a, b)["consistent"])
        b2 = _ev("OK")
        r = au.compare_layers(a, b2)
        self.assertFalse(r["consistent"])
        self.assertIn("formal_verdict_mismatch:'FAIL CLOTH'!='OK'", r["problems"])
        miss = au.compare_layers(a, None)
        self.assertFalse(miss["consistent"])
        self.assertIn("unknown_treated_as_verdict", miss["problems"])
        self.assertEqual(miss["viewer_display"], "未知（证据缺失）")
        self.assertTrue(au.compare_layers(None, None)["consistent"])
        self.assertEqual(au.compare_layers(None, None)["viewer_display"], "未知（证据缺失）")


if __name__ == "__main__":
    unittest.main()
