# -*- coding: utf-8 -*-
import json
import os
import tempfile
import unittest
from tools.viewer import evidence_chain_audit as au


def _ev(verdict="FAIL CLOTH"):
    return {"schema": "pose_evidence_v1",
            "asset": {"id": "a", "dir": "角色甲", "version": {"source_file": "a.blend",
                "source_kind": "blend", "source_sha256": "a" * 64, "geo_hash": "geo1"}},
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
        for bad in ("a" * 63, "z" * 64, "A" * 64):
            b = _ev(); b["asset"]["version"]["source_sha256"] = bad
            state, reasons = au.classify_pose_evidence(b)
            self.assertEqual(state, "partial")
            self.assertTrue(any(r.startswith("source_version_") for r in reasons))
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
        self.assertEqual(cov["version_bound"], 1)


    def test_compare_three_unknown_mismatch_consistent(self):
        a = _ev()
        r = au.compare_three(a, a, a)
        self.assertEqual(r["verdict"], "CONSISTENT")
        self.assertEqual(r["problems"], [])
        u = au.compare_three(a, None, a)
        self.assertEqual(u["verdict"], "UNKNOWN")
        self.assertEqual(u["states"], {"asset": "complete", "status": "missing", "viewer": "complete"})
        self.assertIn("missing:status", u["problems"])
        part = dict(a); part["localization"] = []
        self.assertEqual(au.compare_three(a, part, a)["verdict"], "UNKNOWN")
        bad_sha = _ev(); bad_sha["asset"] = {**bad_sha["asset"],
            "version": {**bad_sha["asset"]["version"], "source_sha256": "b" * 64}}
        m = au.compare_three(a, bad_sha, a)
        self.assertEqual(m["verdict"], "MISMATCH")
        self.assertTrue(any(p.startswith("source_sha256:") for p in m["problems"]))
        bad_sh = _ev(); bad_sh["shadow"]["new_class_fail"] = ["hair"]
        self.assertTrue(any(p.startswith("shadow_new_class_fail:")
                            for p in au.compare_three(a, a, bad_sh)["problems"]))
        bad_geo = _ev(); bad_geo["asset"] = {**bad_geo["asset"],
            "version": {**bad_geo["asset"]["version"], "geo_hash": "geo2"}}
        self.assertTrue(any(p.startswith("geo_hash:")
                            for p in au.compare_three(a, a, bad_geo)["problems"]))


    def test_compare_three_detects_deep_payload_tamper(self):
        a = _ev()
        deep = json.loads(json.dumps(a))
        deep["localization"][0]["p999"] = 9.9
        r = au.compare_three(a, deep, a)
        self.assertEqual(r["verdict"], "MISMATCH")
        self.assertTrue(any(p.startswith("evidence_payload_mismatch:")
                            and "localization" in p for p in r["problems"]))
        # 深层 target 字段例如 face_ids 变化同样必须被拒绝，不能被摘要字段掩盖
        with_target = json.loads(json.dumps(a))
        with_target["localization"][0]["target"] = {"face_ids": [1, 2]}
        tampered = json.loads(json.dumps(with_target))
        tampered["localization"][0]["target"]["face_ids"] = [1, 3]
        self.assertTrue(any(p.startswith("evidence_payload_mismatch:")
                            for p in au.compare_three(with_target, tampered, with_target)["problems"]))
        # 双层比较同样升级为全量 payload 比较
        self.assertFalse(au.compare_layers(a, deep)["consistent"])

    def test_audit_three_way_registered_source_must_match_asset_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "dist"); os.makedirs(os.path.join(root, "角色甲"))
            ev = _ev()
            with open(os.path.join(root, "角色甲", "asset.json"), "w", encoding="utf-8") as f:
                json.dump({"files": {"blend_sha": "b" * 64}, "pose_evidence": ev}, f)
            st = os.path.join(td, "status.json")
            with open(st, "w", encoding="utf-8") as f:
                json.dump({"assets": [{"dir": "角色甲", "pose_evidence": ev,
                                       "files": {"blend": {"freeze_sha": "a" * 64}}}]}, f)
            rep = au.audit_three_way({"a": ev}, root, st)
            row = rep["rows"][0]
            self.assertEqual(row["verdict"], "MISMATCH")
            self.assertFalse(row["registered_source_ok"])
            self.assertTrue(any(p.startswith("registered_source_mismatch:")
                                for p in row["problems"]))

    def test_registered_source_provenance_existing_missing_and_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "dist")
            os.makedirs(os.path.join(root, "blend"))
            fp = os.path.join(root, "blend", "a.blend")
            with open(fp, "wb") as f:
                f.write(b"abc")
            import hashlib
            good = hashlib.sha256(b"abc").hexdigest()
            doc = {"files": {"blend": "blend/a.blend", "blend_sha": good}}
            prov = au.registered_source_provenance(doc, root, "blend")
            self.assertEqual(len(prov), 1)
            self.assertTrue(prov[0]["exists"] and prov[0]["matches"])
            self.assertEqual(au.provenance_warnings(doc, root, "blend"), [])
            doc["files"]["blend_sha"] = "b" * 64
            prov = au.registered_source_provenance(doc, root, "blend")
            self.assertFalse(prov[0]["matches"])
            self.assertEqual(au.provenance_warnings(doc, root, "blend"),
                             ["registered_source_file_sha_mismatch:blend"])
            os.unlink(fp)
            prov = au.registered_source_provenance(doc, root, "blend")
            self.assertFalse(prov[0]["exists"])
            self.assertEqual(au.provenance_warnings(doc, root, "blend"),
                             ["registered_source_file_missing:blend"])
            # 同文件多登记：一条匹配不能掩盖另一条缺失/不符
            fp2 = os.path.join(root, "blend", "b.blend")
            with open(fp2, "wb") as f:
                f.write(b"def")
            good2 = hashlib.sha256(b"def").hexdigest()
            with open(fp, "wb") as f:
                f.write(b"abc")
            doc2 = {"files": {
                "blend": "blend/a.blend", "blend_sha": good,
                "outfits": {"制服": {"blend": "blend/b.blend", "blend_sha": "c" * 64}},
            }}
            self.assertEqual(au.provenance_warnings(doc2, root, "blend"),
                             ["registered_source_file_sha_mismatch:blend"])
            os.unlink(fp2)
            self.assertEqual(au.provenance_warnings(doc2, root, "blend"),
                             ["registered_source_file_missing:blend"])

    def test_three_way_refuses_consistent_when_status_files_missing_or_stale(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "dist"); os.makedirs(os.path.join(root, "角色甲"))
            ev = _ev()
            with open(os.path.join(root, "角色甲", "asset.json"), "w", encoding="utf-8") as f:
                json.dump({"files": {"blend_sha": "a" * 64}, "pose_evidence": ev}, f)
            st = os.path.join(td, "status.json")
            with open(st, "w", encoding="utf-8") as f:
                json.dump({"assets": [{"dir": "角色甲", "pose_evidence": ev}]}, f)
            row = au.audit_three_way({"a": ev}, root, st)["rows"][0]
            self.assertEqual(row["verdict"], "UNKNOWN")
            self.assertTrue(any(p == "status_source_sha_missing:blend" for p in row["problems"]))
            with open(st, "w", encoding="utf-8") as f:
                json.dump({"assets": [{"dir": "角色甲", "pose_evidence": ev,
                                       "files": {"blend": {"freeze_sha": "b" * 64}}}]}, f)
            row = au.audit_three_way({"a": ev}, root, st)["rows"][0]
            self.assertEqual(row["verdict"], "MISMATCH")
            self.assertTrue(any(p.startswith("status_source_mismatch:")
                                for p in row["problems"]))

    def test_multi_asset_dir_uses_id_map_without_cross_leak(self):
        a = _ev()
        b = _ev(); b["asset"] = {**b["asset"], "id": "b"}
        doc = {"files": {"blend_sha": "a" * 64}, "pose_evidences": {"a": a}}
        self.assertIs(au.evidence_for_asset(doc, "a"), a)
        self.assertIsNone(au.evidence_for_asset(doc, "b"))
        doc2 = {"pose_evidences": {"a": a, "b": b}}
        self.assertIs(au.evidence_for_asset(doc2, "b"), b)

    def test_audit_three_way_reads_real_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "dist"); os.makedirs(os.path.join(root, "角色甲"))
            ev = _ev()
            with open(os.path.join(root, "角色甲", "asset.json"), "w", encoding="utf-8") as f:
                json.dump({"pose_evidence": ev}, f)
            st = os.path.join(td, "status.json")
            with open(st, "w", encoding="utf-8") as f:
                json.dump({"assets": [{"dir": "角色甲", "pose_evidence": ev,
                                       "files": {"blend": {"freeze_sha": "a" * 64}}}]}, f)
            ok = au.audit_three_way({"a": ev}, library_root=root, status_path=st)
            self.assertEqual(ok["summary"]["CONSISTENT"], 1)
            with open(os.path.join(root, "角色甲", "asset.json"), "w", encoding="utf-8") as f:
                json.dump({}, f)
            unk = au.audit_three_way({"a": ev}, library_root=root, status_path=st)
            self.assertEqual(unk["summary"]["UNKNOWN"], 1)
            self.assertEqual(unk["rows"][0]["states"]["asset"], "missing")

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
