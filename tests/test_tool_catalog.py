"""Standalone tool catalog is checked on the same Git snapshot as the tools."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infrastructure.docs import docgen
import registry
from infrastructure.lint import rule_contract
import toollint


class ToolCatalog(unittest.TestCase):
    def setUp(self):
        # Tests run inside pre-commit. A temporary repo must not inherit
        # the real commit's alternate index, directory or worktree.
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        scope = patch.dict(os.environ, clean, clear=True)
        scope.start()
        self.addCleanup(scope.stop)

    def git(self, repo, *args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True)

    def test_staged_add_delete_and_untracked(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.git(repo, "init", "-q")
            for filename in ("rigcheck_tools.py", "old.py", "pose/pose_first.py", "core/helper.py", "tests/test_x.py"):
                p = repo / filename
                p.parent.mkdir(exist_ok=True)
                p.touch()
            self.git(repo, "add", ".")
            self.git(repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "initial")
            registry.write_catalog(repo)
            self.git(repo, "add", registry.CATALOG_NAME)
            p = repo / "pose/pose_second.py"
            p.touch()
            self.git(repo, "add", str(p))
            self.git(repo, "rm", "-q", "old.py")
            (repo / "temporary.py").touch()
            (repo / "pose/local.py").touch()
            report = registry.check_catalog(repo, staged=True)
            self.assertEqual(report["missing"], ["pose/pose_second.py"])
            self.assertEqual(report["extra"], ["old.py"])
            self.assertFalse(registry.check_catalog(repo)["missing"])
            registry.write_catalog(repo)
            self.assertTrue(registry.check_catalog(repo, staged=True)["missing"], "must check staged catalog content")
            self.git(repo, "add", registry.CATALOG_NAME)
            self.assertEqual(registry.check_catalog(repo, staged=True)["missing"], [])
            self.assertEqual(registry.check_catalog(repo, staged=True)["extra"], [])
            self.assertNotIn("temporary.py", (repo / registry.CATALOG_NAME).read_text())
            (repo / registry.CATALOG_NAME).unlink()
            self.assertTrue(registry.check_catalog(repo)["error"], "missing catalog must not turn into SKIP")
            self.assertTrue(toollint.check_index_coverage(repo, repo)["error"], "standalone gate must refuse missing catalog")

    def test_fast_gate_refuses_catalog_edited_during_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.git(repo, "init", "-q")
            (repo / "rigcheck_tools.py").touch()
            self.git(repo, "add", "rigcheck_tools.py")
            registry.write_catalog(repo)
            self.git(repo, "add", registry.CATALOG_NAME)
            self.git(repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "initial")
            catalog = repo / registry.CATALOG_NAME
            baseline = catalog.read_text()
            catalog.write_text(baseline + "# before\n")

            def run_rule(*_):
                # Both snapshots say "modified"; raw Git status alone misses this.
                catalog.write_text(baseline + "# during\n")
                return {"n_scripts": 1, "missing": [], "noncanonical": False, "error": ""}

            with patch.object(rule_contract, "fast_rules", return_value={"check_index_coverage"}), \
                    patch.object(toollint, "_tier_call", side_effect=run_rule), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                rc = toollint.run_tier(repo, repo)
            self.assertEqual(rc, 2)
            self.assertIn("内容变了[docs]：TOOL_CATALOG.txt", out.getvalue())

    def test_fast_gate_shares_one_catalog_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.git(repo, "init", "-q")
            (repo / "rigcheck_tools.py").touch()
            self.git(repo, "add", "rigcheck_tools.py")
            registry.write_catalog(repo)
            self.git(repo, "add", registry.CATALOG_NAME)
            self.git(repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "initial")
            reads = []
            read_text = Path.read_text

            def read(path, *args, **kwargs):
                if path == repo / registry.CATALOG_NAME:
                    reads.append(path)
                return read_text(path, *args, **kwargs)

            rules = {"check_index", "check_index_coverage"}
            for missing, expected_rc in ((False, 0), (True, 2)):
                if missing:
                    (repo / registry.CATALOG_NAME).unlink()
                reads.clear()
                with patch.object(rule_contract, "fast_rules", return_value=rules), \
                        patch.object(Path, "read_text", read), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    rc = toollint.run_tier(repo, repo)
                self.assertEqual(rc, expected_rc, out.getvalue())
                self.assertEqual(len(reads), 1, out.getvalue())

    def test_script_buckets_accept_catalog_paths_and_legacy_stems(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pose").mkdir()
            (root / "pose" / "pose_demo.py").write_text('if __name__ == "__main__": pass')
            (root / "legacy_demo.py").write_text('if __name__ == "__main__": pass')
            report = toollint._buckets(root, ["pose/pose_demo.py", "legacy_demo"])
            self.assertEqual(report, {"test": 0, "tool": 0, "standalone": 2, "lib": 0})

    def test_main_docs_snapshot_is_not_regenerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / "_rigcheck"
            tools.mkdir()
            (tools / registry.CATALOG_NAME).write_text(registry.CATALOG_HEADER)
            doc = root / "docs" / "016-fixture.md"
            doc.parent.mkdir()
            text = "<!-- auto:tool-index -->\nOld catalog snapshot\n<!-- /auto -->\n"
            doc.write_text(text)
            problems, _ = docgen.check(root, only=["tool-index"])
            self.assertEqual(problems, [])
            self.assertEqual(docgen.write(root, only=["tool-index"])[0], 0)
            self.assertEqual(doc.read_text(), text)


if __name__ == "__main__":
    unittest.main()
