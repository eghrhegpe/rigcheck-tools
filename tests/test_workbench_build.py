import tempfile
import unittest
from pathlib import Path
from infrastructure.reports.workbench_build import build, row, theme_css
from paths_hash import TOOL_REPO_ROOT, VOLUME_ASSETS
from proc_io import git_run, read_json, write_json

PATH = "gate/角色/角色-常服-v1_g1gate.json"
PIN = "1" * 40

class SnapshotContract(unittest.TestCase):
    def report(self):
        return {"file":f"{VOLUME_ASSETS}/角色/白模/角色-常服-v1.obj","src_sha":"2"*16,
                "verdict":"BLOCKED","g1gate_rev":5,"readouts":{"components":3,"weld_components":3},
                "checks":[{"code":"SELF_INTERSECT","level":"PASS_WITH_LIMITS","exec":"OK","evidence":[{"depth_mm":17.8}]},
                          {"code":"WELD_STUCK","level":"BLOCKED","exec":"OK"},
                          {"code":"UV_ABSENT","level":"PASS_WITH_LIMITS","exec":"SKIPPED"},
                          {"code":"STRUCT_HAND_SPLIT","level":"BLOCKED","exec":"UNVERIFIED"}]}
    def test_preserves_evidence_separately_from_verdict(self):
        r=row(PATH,self.report(),PIN)
        self.assertEqual(r["verdict"],"BLOCKED")
        self.assertEqual(r["checks"]["UV_ABSENT"]["exec"],"SKIPPED")
        self.assertEqual(r["structure"][0]["exec"],"UNVERIFIED")
        self.assertEqual(r["checks"]["SELF_INTERSECT"]["evidence"][0]["depth_mm"],17.8)
        self.assertIn(PIN,r["source"])
    def test_evidence_ref_binds_only_matching_snapshot_payload_and_asset_path(self):
        from core.manifest import s3_block
        raw = self.report()
        check = raw["checks"][0]
        check["face_order"] = {"encoding":"u32le-v1", "source_snapshot":1,
                               "source_sha256":"2"*64,"indices_sha256":"3"*64}
        check["evidence"][0].update(face_a=0, face_b=1)
        ref = row(PATH,raw,PIN)["evidence_ref"]
        ledger = s3_block(raw)
        self.assertEqual(ref["model"], "白模/角色-常服-v1.obj")
        self.assertEqual(ledger["source_ref"], {"asset":"角色","model":ref["model"]})
        self.assertRegex(ref["id"], r"^[a-f0-9]{64}$")
        check["evidence"][0]["face_a"]=2
        self.assertNotEqual(row(PATH,raw,PIN)["evidence_ref"]["id"],ref["id"])
        check["exec"]="SKIPPED"
        self.assertNotIn("evidence_ref",row(PATH,raw,PIN))

    def test_wrong_model_or_version_fails_closed(self):
        raw=self.report();raw["file"]=raw["file"].replace("v1.obj","v2.obj")
        with self.assertRaisesRegex(ValueError,"mismatch"):
            row(PATH,raw,PIN)
    def test_duplicate_check_does_not_replace_original(self):
        raw=self.report();raw["checks"].append(raw["checks"][0])
        with self.assertRaisesRegex(ValueError,"duplicate"):
            row(PATH,raw,PIN)
    def test_preserves_new_blocking_codes_without_claiming_face_mapping(self):
        raw = self.report()
        raw["checks"].append({"code":"DUP_SHELL", "level":"BLOCKED", "exec":"OK",
                              "detail":"重复面 1 片", "action":"查原报告", "evidence":[{"face_a":8}]})
        r = row(PATH, raw, PIN)
        self.assertEqual(r["checks"]["DUP_SHELL"],
                         {"code":"DUP_SHELL","level":"BLOCKED","exec":"OK",
                          "detail":"重复面 1 片","action":"查原报告"})
        self.assertEqual(r["checks"]["STRUCT_HAND_SPLIT"]["exec"], "UNVERIFIED")

    def test_missing_evidence_stays_missing(self):
        raw=self.report()
        raw["checks"][0].pop("evidence")
        self.assertNotIn("evidence",row(PATH,raw,PIN)["checks"]["SELF_INTERSECT"])
    def test_build_reads_committed_chinese_path_not_worktree(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            repo = tmp / "reports"
            repo.mkdir()
            git_run(repo, "init", "-q", check=True)
            path = repo / PATH
            path.parent.mkdir(parents=True)
            report = self.report()
            write_json(path, report)
            git_run(repo, "add", "--", PATH, check=True)
            git_run(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={tmp / 'empty-hooks'}",
                    "commit", "-qm", "G1 fixture", check=True)
            report["verdict"] = "PASS"
            write_json(path, report)  # Not committed; must not change the snapshot.
            out = tmp / "site"
            build(repo, "HEAD", out)
            got = read_json(out / "snapshot.json")
            self.assertEqual(got["cases"][0]["verdict"], "BLOCKED")
            self.assertEqual(got["cases"][0]["key"], PATH)
            self.assertEqual({p.name for p in out.iterdir()},
                             {"index.html","app.mjs","semantics.mjs","style.css","theme.css","snapshot.json","evidence_card.css"})
            canonical = TOOL_REPO_ROOT / "defect_viewer/js/evidence_semantics.mjs"
            self.assertEqual((out / "semantics.mjs").read_bytes(), canonical.read_bytes())
            css = out / "evidence_card.css"
            self.assertEqual(css.read_bytes(), (TOOL_REPO_ROOT / "defect_viewer" / css.name).read_bytes())
            self.assertIn(f'href="./{css.name}"', (out / "index.html").read_text(encoding="utf-8"))
            with self.assertRaisesRegex(ValueError, "must be empty"):
                build(repo, "HEAD", out)

    def test_traversal_not_accepted(self):
        with self.assertRaisesRegex(ValueError,"invalid report"):
            row("gate/../角色-常服-v1_g1gate.json",self.report(),PIN)
class ThemeContract(unittest.TestCase):
    def test_viewer_theme_exports_values_not_page_layout(self):
        viewer = (TOOL_REPO_ROOT / "defect_viewer" / "viewer.css").read_text(encoding="utf-8")
        theme = theme_css(viewer)
        self.assertIn("--panel:#151c26", theme)
        self.assertIn("--grad-primary:linear-gradient", theme)
        self.assertNotIn("overflow:hidden", theme)
        self.assertNotIn("--rail-w", theme)

    def test_missing_or_duplicate_token_refuses_drift(self):
        viewer = (TOOL_REPO_ROOT / "defect_viewer" / "viewer.css").read_text(encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "缺少"):
            theme_css(viewer.replace("--focus-ring:", "--focus-missing:"))
        with self.assertRaisesRegex(ValueError, "重复"):
            theme_css(viewer.replace("--red:", "--red:#000; --red:"))


if __name__=="__main__":
    unittest.main()
