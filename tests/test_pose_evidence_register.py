# -*- coding: utf-8 -*-
import json
import os
import tempfile
import unittest
from tools.viewer import pose_evidence_register as reg


def _doc(aid, adir, sha, kind="blend"):
    return {"schema": "pose_evidence_v1",
            "asset": {"id": aid, "dir": adir, "version": {"source_file": aid + ".blend",
                "source_kind": kind, "source_sha256": sha, "geo_hash": "g1"}},
            "formal": {"verdict": "OK", "is_formal_authority": True},
            "shadow": {"enabled": False, "observation_only": True,
                "impact": "observation_only_never_changes_formal_verdict_or_exit_code"},
            "isolation": {"shadow_never_changes_formal_verdict": True},
            "localization": [], "shadow_localization": []}


class TestPoseEvidenceRegister(unittest.TestCase):
    def _write(self, fp, doc):
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def test_plan_refuses_missing_dir_and_source_mismatch_and_apply_is_strict(self):
        with tempfile.TemporaryDirectory() as td:
            evd = os.path.join(td, "ev"); os.makedirs(evd)
            root = os.path.join(td, "dist")
            os.makedirs(os.path.join(root, "角色甲"))
            os.makedirs(os.path.join(root, "角色乙"))
            # 角色甲登记 blend_sha = b*64，但证据源为 a*64 → 必须跳过
            self._write(os.path.join(root, "角色甲", "asset.json"),
                        {"asset": "jia", "files": {"blend_sha": "b" * 64}})
            # 角色丙目录不存在 → 必须跳过，不得创建
            self._write(os.path.join(root, "角色乙", "asset.json"),
                        {"asset": "yi", "files": {"blend_sha": "a" * 64}})
            st = os.path.join(td, "status.json")
            self._write(st, {"assets": [{"dir": "角色甲"}, {"dir": "角色乙"}]})
            self._write(os.path.join(evd, "pose_evidence_jia.json"), _doc("jia", "角色甲", "a" * 64))
            self._write(os.path.join(evd, "pose_evidence_yi.json"), _doc("yi", "角色乙", "a" * 64))
            self._write(os.path.join(evd, "pose_evidence_bing.json"), _doc("bing", "角色丙", "a" * 64))
            rows = reg.plan_registration(evd, root, st)
            by = {r["asset_id"]: r for r in rows}
            self.assertEqual(by["jia"]["status"], "skip")
            self.assertTrue(by["jia"]["reasons"][0].startswith("source_version_mismatch"))
            self.assertEqual(by["bing"]["status"], "skip")
            self.assertIn("unregistered_asset_dir", by["bing"]["reasons"])
            self.assertFalse(os.path.exists(os.path.join(root, "角色丙")))
            self.assertEqual(by["yi"]["status"], "eligible")
            self.assertEqual(by["yi"]["registered_source_files"], [])
            for r in rows:
                r["_evidence_dir"] = evd
            ar = reg.apply_registration(rows, root, st)
            self.assertEqual(ar["applied"], [{"asset_dir": "角色乙", "asset_id": "yi"}])
            with open(os.path.join(root, "角色甲", "asset.json"), encoding="utf-8") as f:
                a_after = json.load(f)
            self.assertNotIn("pose_evidence", a_after); self.assertNotIn("pose_evidences", a_after)
            with open(os.path.join(root, "角色乙", "asset.json"), encoding="utf-8") as f:
                y_after = json.load(f)
            self.assertEqual(y_after["pose_evidence"]["asset"]["id"], "yi")
            with open(st, encoding="utf-8") as f:
                s_after = json.load(f)
            self.assertNotIn("pose_evidence", s_after["assets"][0])
            self.assertEqual(s_after["assets"][1]["pose_evidence"]["asset"]["id"], "yi")

    def test_same_dir_multi_asset_keeps_both_by_id(self):
        with tempfile.TemporaryDirectory() as td:
            evd = os.path.join(td, "ev"); os.makedirs(evd)
            root = os.path.join(td, "dist"); adir = "千恋万花-丛雨"
            self._write(os.path.join(root, adir, "asset.json"),
                        {"asset": "congyu", "files": {"blend_sha": "a" * 64, "outfits": {"x": {"blend_sha": "a" * 64}}}})
            st = os.path.join(td, "status.json")
            self._write(st, {"assets": [{"dir": adir}]})
            self._write(os.path.join(evd, "pose_evidence_p.json"), _doc("p", adir, "a" * 64))
            self._write(os.path.join(evd, "pose_evidence_q.json"), _doc("q", adir, "a" * 64))
            rows = reg.plan_registration(evd, root, st)
            self.assertEqual([r["status"] for r in rows], ["eligible", "eligible"])
            for r in rows:
                r["_evidence_dir"] = evd
            reg.apply_registration(rows, root, st)
            with open(os.path.join(root, adir, "asset.json"), encoding="utf-8") as f:
                a = json.load(f)
            self.assertEqual(sorted(a["pose_evidences"].keys()), ["p", "q"])
            self.assertEqual(a["pose_evidence"]["asset"]["id"], "p")
            with open(st, encoding="utf-8") as f:
                s = json.load(f)
            rec = s["assets"][0]
            self.assertEqual(sorted(rec["pose_evidences"].keys()), ["p", "q"])
            self.assertEqual(rec["pose_evidence"]["asset"]["id"], "p")


    def test_multi_asset_dir_prefers_primary_source_for_top_level_card(self):
        with tempfile.TemporaryDirectory() as td:
            evd = os.path.join(td, "ev"); os.makedirs(evd)
            root = os.path.join(td, "dist"); adir = "千恋万花-丛雨"
            primary, other = "a" * 64, "b" * 64
            doc = {"asset": "congyu", "files": {"blend_sha": primary,
                    "outfits": {"x": {"blend_sha": other}}},
                    "pose_evidence": _doc("wrong_old", adir, other)}
            self._write(os.path.join(root, adir, "asset.json"), doc)
            st = os.path.join(td, "status.json")
            self._write(st, {"assets": [{"dir": adir,
                    "pose_evidence": _doc("wrong_old", adir, other)}]})
            # 按文件名排序 a_school 在前但 SHA 不是主登记；z_private 才是主登记源。
            self._write(os.path.join(evd, "pose_evidence_a_school.json"), _doc("a_school", adir, other))
            self._write(os.path.join(evd, "pose_evidence_z_private.json"), _doc("z_private", adir, primary))
            rows = reg.plan_registration(evd, root, st)
            self.assertEqual([r["status"] for r in rows], ["eligible", "eligible"])
            for r in rows:
                r["_evidence_dir"] = evd
            reg.apply_registration(rows, root, st)
            with open(os.path.join(root, adir, "asset.json"), encoding="utf-8") as f:
                a = json.load(f)
            self.assertEqual(sorted(a["pose_evidences"].keys()), ["a_school", "z_private"])
            self.assertEqual(a["pose_evidence"]["asset"]["id"], "z_private")
            with open(st, encoding="utf-8") as f:
                s = json.load(f)
            self.assertEqual(s["assets"][0]["pose_evidence"]["asset"]["id"], "z_private")
            self.assertEqual(sorted(s["assets"][0]["pose_evidences"].keys()), ["a_school", "z_private"])

if __name__ == "__main__":
    unittest.main()
