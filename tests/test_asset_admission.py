# -*- coding: utf-8 -*-
import hashlib
import json
import os
import tempfile
import unittest

from tools.viewer import asset_admission as aa
from tools.viewer.evidence_identity import (
    evidence_roles, load_evidence_by_id, registered_source_entries, registered_source_shas,
)

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(obj, (bytes, bytearray)):
        with open(path, "wb") as fh:
            fh.write(obj)
    else:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)


def _evidence(aid, adir, source_file, sha):
    return {
        "schema": "pose_evidence_v1",
        "asset": {"id": aid, "label": "英雄-私服", "dir": adir,
                  "version": {"source_file": source_file, "source_sha256": sha,
                              "source_kind": "blend", "geo_hash": "geo1234567890abc"}},
        "formal": {"verdict": "FAIL SKIN", "raw": "FAIL SKIN", "is_formal_authority": True},
        "shadow": {"enabled": True, "observation_only": True, "verdict_shadow": "FAIL SKIN",
                   "mode": "risk", "extra_poses": 0, "new_class_fail": [],
                   "delta_p999": {"skin": 0.0, "hair": None, "cloth": None},
                   "impact": "observation_only_never_changes_formal_verdict_or_exit_code"},
        "localization": [{
            "part": "Body", "class": "skin", "bone": "DEF-x",
            "target": {"schema": "pose_localization_v1", "space": "gltf_yup_world",
                       "mesh_id": "Body", "mesh_source_hash": HASH_A,
                       "mesh_scope_source_hash": HASH_B, "face_order_hash": HASH_C,
                       "vertex_offset": 0, "vertex_count": 4,
                       "vertex_ids": [0, 1], "face_ids": [0],
                       "bone": "DEF-x", "pose_deg": 30.0, "mesh_part": "skin", "class": "skin"},
        }],
        "shadow_localization": [{"part": "Body"}],
        "isolation": {"formal_equal_when_shadow_on": True,
                      "shadow_never_changes_formal_verdict": True},
    }


def _defect(sha, source):
    return {
        "generated": "2026-12-21T00:00:00+08:00", "source": source, "src_sha256": sha,
        "defect_rev": 2, "space": "gltf_yup_world",
        "mesh_scope_source_hash": HASH_B,
        "mesh_source_hashes": {"Body": HASH_A},
        "mesh_face_order_hashes": {"Body": HASH_C},
        "meshes": [{"name": "Body", "offset": 0, "count": 4}],
        "positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
        "triangles": [0, 1, 2], "poses": [{"bone": "DEF-x", "axis": "X", "deg": 30}],
    }


class TestAssetAdmission(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.lib = os.path.join(root, "rigcheck-dist")
        self.asset_dir = "角色"
        self.blob = b"hero-blend-bytes"
        self.sha = hashlib.sha256(self.blob).hexdigest()
        self.source = os.path.join(self.lib, self.asset_dir, "hero.blend")
        _write(self.source, self.blob)
        self.ev = _evidence("hero", self.asset_dir, "hero.blend", self.sha)
        self.asset_doc = {"asset": "hero",
                          "files": {"blend": "角色/hero.blend", "blend_sha": self.sha},
                          "pose_evidence": self.ev}
        self.asset_json = os.path.join(self.lib, self.asset_dir, "asset.json")
        _write(self.asset_json, self.asset_doc)
        self.ev_path = os.path.join(root, "evidence", "pose_evidence_hero.json")
        _write(self.ev_path, self.ev)
        self.defect_path = os.path.join(root, "defect_hero.json")
        _write(self.defect_path, _defect(self.sha, "rigcheck-dist/角色/hero.blend"))

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, asset_json=None, target="角色"):
        return aa.admission_check(asset_json or self.asset_json, self.lib,
                                  self.ev_path, self.defect_path, target)

    def test_ready_for_registered_asset(self):
        doc = self._run()
        self.assertTrue(doc["ready_to_register"])
        self.assertEqual(doc["blocking"], [])
        self.assertEqual(doc["source_sha256_actual"], self.sha)
        self.assertEqual(doc["next_steps"][0], "将候选 asset.json 与源件放入正式资产目录并 git add/commit")

    def test_tampered_source_blocks(self):
        _write(self.source, b"tampered")
        doc = self._run()
        self.assertFalse(doc["ready_to_register"])
        self.assertIn("source_actual_equals_declared", doc["blocking"])
        self.assertIn("source_actual_equals_evidence", doc["blocking"])

    def test_target_dir_mismatch_blocks(self):
        doc = self._run(target="别的目录")
        self.assertFalse(doc["ready_to_register"])
        self.assertIn("target_dir_matches_evidence", doc["blocking"])

    def test_asset_evidence_copy_mismatch_blocks(self):
        self.asset_doc["pose_evidence"]["formal"]["verdict"] = "OK"
        _write(self.asset_json, self.asset_doc)
        doc = self._run()
        self.assertFalse(doc["ready_to_register"])
        self.assertIn("asset_evidence_copy_consistent", doc["blocking"])

    def test_defect_sha_and_rev_block(self):
        d = _defect("d" * 64, "rigcheck-dist/角色/hero.blend")
        d["defect_rev"] = 1
        _write(self.defect_path, d)
        doc = self._run()
        self.assertFalse(doc["ready_to_register"])
        self.assertIn("defect_sha_full64_equals_evidence", doc["blocking"])
        self.assertIn("defect_rev_ge_2", doc["blocking"])

    def test_multi_outfit_asset_selects_matching_blend(self):
        alt_blob = b"second-outfit-blend"
        alt_sha = hashlib.sha256(alt_blob).hexdigest()
        alt_path = os.path.join(self.lib, self.asset_dir, "other.blend")
        _write(alt_path, alt_blob)
        self.ev = _evidence("hero_other", self.asset_dir, "other.blend", alt_sha)
        self.asset_doc = {
            "asset": "hero",
            "files": {"blend": "角色/hero.blend", "blend_sha": self.sha,
                      "outfits": {"Other": {"blend": "角色/other.blend", "blend_sha": alt_sha}}},
            "pose_evidences": {"hero_other": self.ev},
        }
        _write(self.asset_json, self.asset_doc)
        _write(self.ev_path, self.ev)
        _write(self.defect_path, _defect(alt_sha, "rigcheck-dist/角色/other.blend"))
        doc = self._run()
        self.assertTrue(doc["ready_to_register"], doc["blocking"])
        self.assertTrue(doc["source_path"].endswith("other.blend"))

    def test_registered_source_entries_supports_blend_and_glb(self):
        doc = {"files": {
            "blend": "a.blend", "blend_sha": "A" * 64,
            "glb": "a.glb", "glb_sha": "b" * 64,
            "outfits": {"Other": {"blend": "b.blend", "blend_sha": "c" * 64}},
            "ignore": {"blend": "x.blend", "blend_sha": "short"},
        }}
        blend = registered_source_entries(doc, "blend")
        self.assertEqual([(e["path"], e["sha"]) for e in blend],
                         [("a.blend", "a" * 64), ("b.blend", "c" * 64)])
        glb = registered_source_entries(doc, "glb")
        self.assertEqual([(e["path"], e["sha"]) for e in glb], [("a.glb", "b" * 64)])
        self.assertEqual(registered_source_entries(doc, "obj"), [])
        self.assertEqual(registered_source_entries(None, "blend"), [])

    def test_load_evidence_by_id_skips_missing_bad_and_non_mapping(self):
        with tempfile.TemporaryDirectory() as td:
            _write(os.path.join(td, "pose_evidence_a.json"), {"schema": "pose_evidence_v1"})
            with open(os.path.join(td, "pose_evidence_b.json"), "w", encoding="utf-8") as fh:
                fh.write("{broken")
            out = load_evidence_by_id(
                [{"asset_id": "a"}, {"asset_id": "b"}, {"asset_id": "c"}, None], td)
            self.assertEqual(list(out), ["a"])
            self.assertEqual(out["a"]["schema"], "pose_evidence_v1")

    def test_registered_source_shas_public_semantics(self):
        doc = {"files": {
            "blend_sha": "A" * 64,
            "glb_sha": "b" * 64,
            "outfits": {"Other": {"blend_sha": "c" * 64}},
            "bad": {"blend_sha": "short"},
        }}
        self.assertEqual(registered_source_shas(doc, "blend"), {"a" * 64, "c" * 64})
        self.assertEqual(registered_source_shas(doc, "glb"), {"b" * 64})
        self.assertEqual(registered_source_shas(doc, "obj"), set())
        self.assertEqual(registered_source_shas({"files": {"blend_sha": "d" * 64}}, "blend"),
                         {"d" * 64})
        self.assertEqual(registered_source_shas(None, "blend"), set())

    def test_evidence_roles_shared_policy_handles_malformed(self):
        roles = evidence_roles(None)
        self.assertEqual(roles["formal_verdict"], "")
        self.assertFalse(roles["formal_is_authority"])
        self.assertFalse(roles["shadow_observation_only"])
        self.assertFalse(roles["shadow_never_changes_formal"])
        good = evidence_roles({
            "formal": {"verdict": "OK", "is_formal_authority": True},
            "shadow": {"verdict_shadow": "WARN", "observation_only": True},
            "isolation": {"shadow_never_changes_formal_verdict": True},
        })
        self.assertEqual(good["formal_verdict"], "OK")
        self.assertEqual(good["shadow_verdict"], "WARN")
        self.assertTrue(good["formal_is_authority"] and good["shadow_observation_only"]
                        and good["shadow_never_changes_formal"])
        bad = evidence_roles({"formal": [], "shadow": "x", "isolation": 3})
        self.assertEqual(bad["formal_verdict"], "")
        self.assertFalse(bad["shadow_enabled"])

    def test_missing_asset_json_blocks(self):
        doc = self._run(asset_json=os.path.join(self.tmp.name, "missing.json"))
        self.assertFalse(doc["ready_to_register"])
        self.assertIn("asset_json_present", doc["blocking"])


if __name__ == "__main__":
    unittest.main()
