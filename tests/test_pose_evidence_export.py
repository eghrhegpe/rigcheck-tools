# -*- coding: utf-8 -*-
import unittest
from bind import bind_pose_evidence_export as pe


def _gate(verdict="FAIL HAIR+CLOTH"):
    return {"verdict": "FAIL", "g6": {
        "verdict": verdict, "worst": {
            "skin": None,
            "hair": {"p999": 25.438, "max": 83.537, "part": "hair_long_R_01"},
            "cloth": {"p999": 81.153, "max": 83.271, "part": "other_03"}},
        "parts": [{"part": "other_03", "class": "cloth", "p999": 81.153,
                   "spike_rate": 0.07, "worst_bone": "DEF-thigh.R", "deg": 60.0}]}}


def _shadow(verdict="FAIL HAIR+CLOTH"):
    d = _gate(verdict)
    d["g6"]["shadow"] = {
        "verdict_fixed": verdict, "verdict_shadow": verdict,
        "verdict_shadow_raw": verdict, "new_class_fail": ["skin"],
        "delta_p999": {"skin": 0.5, "hair": 0.0, "cloth": 0.0},
        "worst_shadow": {"skin": {"p999": 2.5, "max": 4.0, "part": "body",
                                  "bone": "DEF-upper_arm.L", "x": -60.0, "z": 60.0},
                         "hair": None, "cloth": None},
        "extra_poses": 12, "extra_cells": 12, "mode": "risk",
        "refined_points": 12, "poses_scanned": 60, "elapsed_s": 1.2}
    return d


class TestPoseEvidenceExport(unittest.TestCase):
    def test_build_layers_and_isolation(self):
        ev = pe.build_evidence("congyu", "丛雨", _gate(), _shadow())
        self.assertEqual(ev["schema"], "pose_evidence_v1")
        self.assertEqual(ev["formal"]["verdict"], "FAIL HAIR+CLOTH")
        self.assertTrue(ev["formal"]["is_formal_authority"])
        self.assertTrue(ev["shadow"]["observation_only"])
        self.assertEqual(ev["shadow"]["new_class_fail"], ["skin"])
        self.assertTrue(ev["isolation"]["formal_equal_when_shadow_on"])
        self.assertEqual(ev["localization"][0]["part"], "other_03")
        self.assertEqual(ev["shadow_localization"][0]["part"], "body")

    def test_missing_shadow_stays_disabled_and_unchanged(self):
        ev = pe.build_evidence("congyu", "丛雨", _gate(), _gate())
        self.assertFalse(ev["shadow"]["enabled"])
        self.assertEqual(ev["shadow"]["new_class_fail"], [])
        self.assertEqual(ev["formal"]["verdict"], "FAIL HAIR+CLOTH")

    def test_real_mesh_scope_attaches_target_and_counts_coverage(self):
        g = _gate()
        g["g6"]["parts"][0].update({"worst_edge": [1, 2], "worst_faces": [0]})
        g["mesh_scope"] = {
            "source_hash": "scope-h", "mesh_order": ["other_03"],
            "vertex_counts": {"other_03": 5}, "tri_counts": {"other_03": 3},
            "mesh_source_hashes": {"other_03": "mesh-h"},
            "face_order_hashes": {"other_03": "fo-h"},
            "mesh_parts": {"other_03": "clothing"},
            "parts": {"clothing": {"meshes": ["other_03"]}},
        }
        ev = pe.build_evidence("congyu", "丛雨", g)
        row = ev["localization"][0]
        self.assertEqual(row["target"]["mesh_id"], "other_03")
        self.assertEqual(row["target"]["mesh_source_hash"], "mesh-h")
        self.assertEqual(row["target"]["mesh_scope_source_hash"], "scope-h")
        self.assertEqual(row["target"]["vertex_ids"], [1, 2])
        self.assertEqual(row["target"]["face_ids"], [0])
        self.assertEqual(row["target"]["face_order_hash"], "fo-h")
        self.assertEqual(ev["localization_target_coverage"],
                         {"rows": 1, "with_target": 1, "rate": 1.0})

    def test_formal_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            pe.build_evidence("congyu", "丛雨", _gate("FAIL HAIR+CLOTH"), _shadow("FAIL SKIN"))


if __name__ == "__main__":
    unittest.main()
