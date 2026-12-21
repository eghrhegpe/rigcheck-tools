# -*- coding: utf-8 -*-
import hashlib
import json
import os
import tempfile
import unittest

from tools.viewer import evidence_sha_closure as sc


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(data, (bytes, bytearray)):
        with open(path, "wb") as f:
            f.write(data)
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)


class TestEvidenceShaClosure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.repo = os.path.join(self.root, "AI-3d-model-library")
        self.lib = os.path.join(self.repo, "rigcheck-dist")
        self.reports = os.path.join(self.root, "reports")
        self.evdir = os.path.join(self.root, "evidence")
        self.blob = b"hero-blend-bytes"
        self.sha = hashlib.sha256(self.blob).hexdigest()
        self.source = os.path.join(self.lib, "角色", "hero.blend")
        _write(self.source, self.blob)
        self.manifest = {"assets": [{"asset_id": "hero", "label": "英雄-私服",
                                     "path": self.source}]}
        self.ev = {
            "schema": "pose_evidence_v1",
            "asset": {"id": "hero", "label": "英雄-私服", "dir": "角色",
                      "version": {"source_file": "hero.blend", "source_sha256": self.sha,
                                  "source_kind": "blend", "geo_hash": "geo-1"}},
            "formal": {"verdict": "FAIL SKIN", "is_formal_authority": True},
            "shadow": {"enabled": False, "observation_only": True},
            "localization": [{"part": "Body", "target": {
                "schema": "pose_localization_v1", "space": "gltf_yup_world",
                "mesh_id": "Body", "mesh_part": "skin", "mesh_source_hash": "mesh-h",
                "mesh_scope_source_hash": "scope-h", "face_order_hash": "fo-h",
                "bone": "DEF-spine", "pose_deg": 45.0, "vertex_offset": 0,
                "vertex_count": 3, "vertex_ids": [0, 1], "face_ids": [0]}}],
        }
        self.defect = {
            "source": "rigcheck-dist/角色/hero.blend", "src_sha256": self.sha,
            "defect_rev": 2, "space": "gltf_yup_world",
            "mesh_scope_source_hash": "scope-h",
            "mesh_source_hashes": {"Body": "mesh-h"},
            "mesh_face_order_hashes": {"Body": "fo-h"},
            "meshes": [{"name": "Body", "offset": 0, "count": 3}],
            "positions": [0, 0, 0, 1, 0, 0, 0, 1, 0],
            "triangles": [0, 1, 2],
            "poses": [{"bone": "DEF-spine", "deg": 45.0}],
        }
        _write(os.path.join(self.evdir, "pose_evidence_hero.json"), self.ev)
        _write(os.path.join(self.reports, "defect", "角色", "defect_hero.json"), self.defect)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self):
        return sc.audit(self.manifest, self.evdir, self.reports, self.lib)

    def test_full_sha_chain_ready_and_identity_graph(self):
        doc = self._run()
        row = doc["rows"][0]
        self.assertTrue(row["same_report_ready"], row["failures"])
        self.assertEqual(row["source_sha256_actual"], self.sha)
        self.assertEqual(row["evidence_source_sha256"], self.sha)
        self.assertEqual(row["defect_src_sha256"], self.sha)
        self.assertEqual(row["target_rows"], 1)
        self.assertEqual(row["target_bound_rows"], 1)
        g = row["identity_graph"]
        self.assertEqual(g["source"]["sha256"], self.sha)
        self.assertEqual(g["report"]["src_sha256"], self.sha)
        self.assertEqual(g["geometry"]["mesh_face_order_hashes"], {"Body": "fo-h"})
        self.assertEqual(row["registration_readiness"]["blocking_reasons"],
                         ["asset_identity_unconfirmed", "asset_dir_unregistered"])

    def test_legacy_short_defect_sha_is_not_ready(self):
        self.defect["src_sha256"] = self.sha[:16]
        _write(os.path.join(self.reports, "defect", "角色", "defect_hero.json"), self.defect)
        row = self._run()["rows"][0]
        self.assertFalse(row["same_report_ready"])
        self.assertFalse(row["checks"]["defect_sha256_full"])
        self.assertFalse(row["checks"]["defect_sha256_matches_evidence"])
        self.assertIn("defect_sha256_full", row["failures"])

    def test_source_byte_change_breaks_sha_chain(self):
        _write(self.source, b"tampered")
        row = self._run()["rows"][0]
        self.assertFalse(row["same_report_ready"])
        self.assertFalse(row["checks"]["source_sha256_matches_evidence"])
        self.assertIn("source_sha256_mismatch", row["registration_readiness"]["blocking_reasons"])

    def test_face_order_and_rev_are_required(self):
        self.defect["mesh_face_order_hashes"] = {"Body": "fo-other"}
        self.defect["defect_rev"] = 1
        _write(os.path.join(self.reports, "defect", "角色", "defect_hero.json"), self.defect)
        row = self._run()["rows"][0]
        self.assertFalse(row["same_report_ready"])
        self.assertIn("defect_rev_ge_2", row["failures"])
        self.assertTrue(any("face_order_hash_mismatch" in x for x in row["failures"]))

    def test_missing_target_row_is_not_ready(self):
        self.ev["localization"] = [{"part": "Body"}]
        _write(os.path.join(self.evdir, "pose_evidence_hero.json"), self.ev)
        row = self._run()["rows"][0]
        self.assertFalse(row["same_report_ready"])
        self.assertIn("all_rows_target_bound", row["failures"])


if __name__ == "__main__":
    unittest.main()
