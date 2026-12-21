# -*- coding: utf-8 -*-
import unittest
from bind import bind_pose_evidence_export as pose_evidence_export as pe
from tools.viewer import pose_evidence_check as chk


class TestPoseEvidenceViewer(unittest.TestCase):
    def test_valid_and_tampered_shadow(self):
        gate = {"g6": {"verdict": "FAIL CLOTH", "worst": {}, "parts": []}}
        sh = {"g6": {"verdict": "FAIL CLOTH", "shadow": {
            "verdict_shadow": "FAIL CLOTH", "mode": "risk", "extra_poses": 12,
            "new_class_fail": [], "delta_p999": {}}}}
        doc = pe.build_evidence("moko", "茉子", gate, sh)
        self.assertEqual(chk.validate(doc), [])
        doc["shadow"]["observation_only"] = False
        self.assertIn("shadow_not_observation_only", chk.validate(doc))
        self.assertIn("shadow_verdict_without_enabled", chk.validate(
            {**doc, "shadow": {**doc["shadow"], "enabled": False}}))


if __name__ == "__main__":
    unittest.main()
