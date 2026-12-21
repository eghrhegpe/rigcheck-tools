# -*- coding: utf-8 -*-
import hashlib
import json
import os
import subprocess
import tempfile
import unittest

from infrastructure.registry import status_schema
from tools.viewer import delivery_acceptance as da

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64


def _default(spec):
    if isinstance(spec, str):
        choices = spec.split("|")
        if "null" in choices:
            return None
        t = choices[0]
        return {"str": "", "int": 0, "float": 0.0, "bool": False,
                "list": [], "dict": {}}.get(t)
    kind, sub = spec
    if kind == "opt":
        return _default(sub)
    if kind == "list":
        return []
    if kind == "dict":
        return {}
    if kind == "obj":
        return {k: _default(v) for k, v in (sub or {}).items()
                if not (isinstance(v, tuple) and v and v[0] == "opt")}
    return None


def _minimal_status(asset_dir, sha, evidence):
    doc = {k: _default(v) for k, v in status_schema.TOP.items()}
    asset = {k: _default(v) for k, v in status_schema.ASSET.items()
             if not (isinstance(v, tuple) and v and v[0] == "opt")}
    asset["dir"] = asset_dir
    asset["dir_path"] = os.path.join("/tmp", asset_dir)
    asset["files"] = {"blend": {"raw": "角色/hero.blend", "freeze_sha": sha}}
    asset["pose_evidences"] = {evidence["asset"]["id"]: evidence}
    doc["assets"] = [asset]
    return doc


def _evidence(aid, adir, source_file, sha):
    return {
        "schema": "pose_evidence_v1",
        "asset": {"id": aid, "label": "英雄-私服", "dir": adir,
                  "version": {"source_file": source_file, "source_sha256": sha,
                              "source_kind": "blend", "geo_hash": "geo1234567890abc"}},
        "formal": {"verdict": "FAIL SKIN", "raw": "FAIL SKIN", "is_formal_authority": True},
        "shadow": {"enabled": True, "observation_only": True, "verdict_shadow": "FAIL SKIN",
                   "new_class_fail": []},
        "localization": [{
            "part": "Body", "class": "skin", "bone": "DEF-x",
            "target": {"schema": "pose_localization_v1", "space": "gltf_yup_world",
                       "mesh_id": "Body", "mesh_source_hash": HASH_A,
                       "mesh_scope_source_hash": HASH_B, "face_order_hash": HASH_C,
                       "vertex_offset": 0, "vertex_count": 4,
                       "vertex_ids": [0, 1], "face_ids": [0],
                       "bone": "DEF-x", "pose_deg": 30.0, "mesh_part": "skin", "class": "skin"},
        }],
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


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(obj, (bytes, bytearray)):
        with open(path, "wb") as fh:
            fh.write(obj)
    else:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)


class TestDeliveryAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.repo = os.path.join(root, "AI-3d-model-library")
        self.lib = os.path.join(self.repo, "rigcheck-dist")
        self.reports = os.path.join(root, "reports")
        self.evdir = os.path.join(root, "evidence")
        self.blob = b"hero-blend-bytes"
        self.sha = hashlib.sha256(self.blob).hexdigest()
        self.source = os.path.join(self.lib, "角色", "hero.blend")
        _write(self.source, self.blob)
        self.asset_dir = "角色"
        self.ev = _evidence("hero", self.asset_dir, "hero.blend", self.sha)
        self.asset_doc = {"asset": "hero",
                          "files": {"blend": "角色/hero.blend", "blend_sha": self.sha},
                          "pose_evidence": self.ev}
        _write(os.path.join(self.lib, self.asset_dir, "asset.json"), self.asset_doc)
        self.status_path = os.path.join(self.reports, "status.json")
        _write(self.status_path, _minimal_status(self.asset_dir, self.sha, self.ev))
        _write(os.path.join(self.reports, "defect", self.asset_dir, "defect_hero.json"),
               _defect(self.sha, "rigcheck-dist/角色/hero.blend"))
        _write(os.path.join(self.evdir, "pose_evidence_hero.json"), self.ev)
        self.manifest = {
            "assets": [{"asset_id": "hero", "label": "英雄-私服", "dir": self.asset_dir,
                        "path": os.path.join(self.repo, "rigcheck-dist/角色/hero.blend")}]
        }
        subprocess.check_call(["git", "init", "-q"], cwd=self.lib)
        subprocess.check_call(["git", "-C", self.lib, "config", "user.name", "t"])
        subprocess.check_call(["git", "-C", self.lib, "config", "user.email", "t@t"])
        subprocess.check_call(["git", "-C", self.lib, "add", "角色/hero.blend", "角色/asset.json"])
        subprocess.check_call(["git", "-C", self.lib, "commit", "-qm", "fixture"])

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self):
        return da.evaluate(self.manifest, self.evdir, self.reports, self.lib, self.status_path)

    def test_pass_all_registered(self):
        doc = self._run()
        self.assertEqual(doc["gate"]["status"], "PASS")
        self.assertEqual(doc["gate"]["blocking"], [])
        self.assertEqual(doc["summary"]["sha_closure_ready"], 1)
        self.assertEqual(doc["summary"]["verdict_binding_ok"], 1)
        self.assertEqual(doc["summary"]["registered_sources_tracked"], 1)
        self.assertEqual(doc["summary"]["three_way"]["CONSISTENT"], 1)

    def test_defect_sha_mismatch_blocks(self):
        p = os.path.join(self.reports, "defect", self.asset_dir, "defect_hero.json")
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        d["src_sha256"] = "d" * 64
        _write(p, d)
        doc = self._run()
        self.assertEqual(doc["gate"]["status"], "FAIL")
        self.assertTrue(any("defect_sha256_matches_evidence" in x for x in doc["gate"]["blocking"]))

    def test_formal_non_authority_blocks_verdict_binding(self):
        self.ev["formal"]["is_formal_authority"] = False
        _write(os.path.join(self.evdir, "pose_evidence_hero.json"), self.ev)
        doc = self._run()
        self.assertEqual(doc["gate"]["status"], "FAIL")
        self.assertTrue(any("verdict:formal_not_authority" in x for x in doc["gate"]["blocking"]))

    def test_registered_source_untracked_blocks(self):
        subprocess.check_call(["git", "-C", self.lib, "rm", "-q", "--cached", "角色/hero.blend"])
        doc = self._run()
        self.assertEqual(doc["gate"]["status"], "FAIL")
        self.assertTrue(any("registered_source_not_tracked_in_library_git" in x
                            for x in doc["gate"]["blocking"]))

    def test_status_schema_error_blocks(self):
        with open(self.status_path, encoding="utf-8") as fh:
            s = json.load(fh)
        del s["generated"]
        _write(self.status_path, s)
        doc = self._run()
        self.assertEqual(doc["gate"]["status"], "FAIL")
        self.assertTrue(any(x.startswith("status_schema_errors:") for x in doc["gate"]["blocking"]))


    def test_identity_ledger_is_sanitized_and_deterministic(self):
        doc = self._run()
        l1 = da.build_identity_ledger(doc)
        l2 = da.build_identity_ledger(self._run())
        self.assertEqual(l1["schema"], "evidence_identity_ledger_v1")
        self.assertEqual(l1["ledger_digest"], l2["ledger_digest"])
        self.assertEqual(len(l1["ledger_digest"]), 64)
        self.assertEqual(l1["gate"], "PASS")
        text = json.dumps(l1, ensure_ascii=False, sort_keys=True)
        self.assertNotIn(self.tmp.name, text)
        self.assertNotIn("source_path", l1["assets"][0])
        self.assertEqual(l1["assets"][0]["source"]["sha256"], self.sha)
        self.assertEqual(l1["assets"][0]["report"]["defect_rev"], 2)
        self.assertEqual(len(l1["assets"][0]["evidence"]["payload_sha256"]), 64)

    def test_cli_check_ledger_match_and_tamper(self):
        manifest_path = os.path.join(self.tmp.name, "manifest.json")
        _write(manifest_path, self.manifest)
        base = ["--manifest", manifest_path, "--evidence-dir", self.evdir,
                "--reports-root", self.reports, "--library-root", self.lib,
                "--status", self.status_path]
        ledger = os.path.join(self.tmp.name, "identity_ledger.json")
        self.assertEqual(da.main(base + ["--ledger-out", ledger]), 0)
        self.assertEqual(da.main(base + ["--check-ledger", ledger]), 0)
        with open(ledger, encoding="utf-8") as fh:
            data = json.load(fh)
        data["ledger_digest"] = "0" * 64
        _write(ledger, data)
        self.assertEqual(da.main(base + ["--check-ledger", ledger]), 1)

    def test_unknown_archive_only_is_known_limit_not_failure(self):
        aid, adir = "archive_only", "（未登记）归档"
        other_blob = b"archive-only-blend"
        other_sha = hashlib.sha256(other_blob).hexdigest()
        other_src = os.path.join(self.tmp.name, "archive", "other.blend")
        _write(other_src, other_blob)
        ev = _evidence(aid, adir, "other.blend", other_sha)
        _write(os.path.join(self.evdir, "pose_evidence_%s.json" % aid), ev)
        _write(os.path.join(self.reports, "defect", adir, "defect_%s.json" % aid),
               _defect(other_sha, other_src))
        self.manifest["assets"].append({"asset_id": aid, "label": "归档-未知",
                                        "dir": adir, "path": other_src})
        doc = self._run()
        self.assertEqual(doc["gate"]["status"], "PASS_WITH_KNOWN_LIMITS")
        self.assertEqual(doc["summary"]["unknown_unregistered_assets"], 1)
        self.assertIn("archive_only_unregistered:1", doc["gate"]["warnings"])
        self.assertEqual(doc["gate"]["exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
