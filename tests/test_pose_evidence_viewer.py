# -*- coding: utf-8 -*-
import os
import tempfile
import unittest
from bind import bind_pose_evidence_export as pe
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

    def test_version_binding_and_invalid_sha(self):
        gate = {"g6": {"verdict": "FAIL CLOTH", "worst": {}, "parts": []}}
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "scan.blend")
            with open(src, "wb") as f:
                f.write(b"blend-source")
            doc = pe.build_evidence("a", "甲", gate, asset_dir="角色甲",
                                    source_path=src, geo_hash="abc123")
            ver = doc["asset"]["version"]
            self.assertEqual(ver["source_file"], "scan.blend")
            self.assertEqual(len(ver["source_sha256"]), 64)
            self.assertEqual(ver["geo_hash"], "abc123")
            self.assertEqual(doc["asset"]["dir"], "角色甲")
            self.assertEqual(ver["source_kind"], "blend")
            self.assertEqual(chk.validate(doc), [])
            bad = {**doc, "asset": {**doc["asset"], "version": {**ver, "source_sha256": "xyz"}}}
            self.assertIn("asset_source_sha256_invalid", chk.validate(bad))
            up = {**doc, "asset": {**doc["asset"], "version": {**ver, "source_sha256": "A" * 64}}}
            self.assertIn("asset_source_sha256_uppercase_not_allowed", chk.validate(up))
            doc2 = pe.build_evidence("a", "甲", gate)
            doc2["localization"] = [{"part": "body", "target": {"schema": "pose_localization_v1", "mesh_id": "body"}}]
            probs = chk.validate(doc2)
            self.assertTrue(any(p.startswith("localization_target_invalid[0]:") for p in probs))


if __name__ == "__main__":
    unittest.main()
