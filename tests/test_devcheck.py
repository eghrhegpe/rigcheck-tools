"""负控：布局混放、空壳仓、LFS 指针、旧 Blender 与跨仓漂移不能判就绪。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import blender_path as BP
from infrastructure.ci import devcheck as D


class DevcheckTests(unittest.TestCase):
    def test_discovery_shim_forwards_the_runtime_under_test(self):
        from infrastructure.registry import blender_path as shim

        self.assertIs(shim.asset_runtime, BP.asset_runtime)
        self.assertIs(D.asset_runtime, BP.asset_runtime)

    def test_layout_does_not_mix_roots(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "main"
            tools = root / "_rigcheck"
            tools.mkdir(parents=True)
            (root / "rigcheck-assets").mkdir()
            self.assertEqual(D.workspace(tools)[0], "B")
            (root.parent / "rigcheck-dist").mkdir()
            self.assertEqual(D.workspace(tools)[0], "mixed")
            (root / "rigcheck-assets").rmdir()
            self.assertEqual(D.workspace(tools)[0], "A")

    def test_not_a_repo_if_git_finds_only_ancestor(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            child = root / "reports"
            child.mkdir()
            self.assertIsNone(D.repo_state(child))

    def test_pointer_is_not_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "x.blend").write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
            self.assertFalse(D.has_payload(root, {".blend"}))
            (root / "y.blend").write_bytes(b"BLENDER17-01v0502")
            self.assertTrue(D.has_payload(root, {".blend"}))

    def test_auto_selection_skips_old_executable_and_deduplicates(self):
        old = "/old/blender"  # noqa: B2
        good = "/workspace-new/blender"  # noqa: B2
        with patch.dict(BP.os.environ, {}, clear=True), \
                patch.object(BP, "_auto_cands", return_value=iter([old, old, good])), \
                patch.object(BP, "_probe_version", side_effect=[
                    ((4, 3, 2), "Blender 4.3.2"), ((5, 2, 5), "Blender 5.2.5")]) as probe:
            self.assertEqual(BP.asset_runtime(), (good, "Blender 5.2.5"))
            self.assertEqual([c.args[0] for c in probe.call_args_list], [old, good])  # noqa: B2

    def test_explicit_old_executable_does_not_silently_fall_back(self):
        old = "/old/blender"  # noqa: B2
        with patch.dict(BP.os.environ, {"RIGCHECK_BLENDER": old}, clear=True), \
                patch.object(BP, "_auto_cands") as auto, \
                patch.object(BP.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "Blender 4.3.2\n", "")
            exe, why = BP.asset_runtime()
            self.assertIsNone(exe)
            self.assertIn("RIGCHECK_BLENDER", why)
            self.assertIn("4.3.2", why)
            auto.assert_not_called()
            self.assertEqual(run.call_args.args[0], [old, "--version"])

    def test_unrecognized_binary_is_not_a_runtime(self):
        with patch.dict(BP.os.environ, {}, clear=True), \
                patch.object(BP, "_auto_cands", return_value=iter(["fake-blender"])), \
                patch.object(BP.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "not Blender\n", "")
            self.assertFalse(D.blender_status()[0])

    def test_preparation_uses_current_environment_and_profile(self):
        demo = D.install_argv("demo")
        tools = D.install_argv("tools")
        self.assertEqual(demo[:5], [sys.executable, "-m", "pip", "--require-virtualenv", "install"])
        self.assertNotIn("-r", demo)
        self.assertIn(str(D.TOOLS / "requirements-ci.txt"), tools)
        self.assertEqual(demo[-2:], ["-e", str(D.TOOLS)])

    def test_bootstrap_starts_without_third_party_packages(self):
        p = subprocess.run([sys.executable, "-S", str(D.TOOLS / "infrastructure" / "ci" / "devcheck.py"), "--help"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--install", p.stdout)

    def test_install_refuses_base_interpreter(self):
        with patch.object(D.sys, "prefix", D.sys.base_prefix), patch.object(D, "run_capture") as call:
            with self.assertRaises(SystemExit) as result:
                D.main(["tools", "--install"])
            self.assertEqual(result.exception.code, 2)
            call.assert_not_called()

    def test_expected_shas_reject_dirty_and_drift(self):
        paths = dict(main=Path("main"), tools=Path("tools"))
        expected = dict(main="abc", tools="abc")
        states = dict(main={"commit": "abc", "dirty": True}, tools={"commit": "def", "dirty": False})
        with patch.object(D, "workspace", return_value=("B", {**paths, **{
            v: Path(v) for v in ("rigcheck-assets", "rigcheck-dist")}})), \
                patch.object(D, "repo_state", side_effect=lambda p: states.get(p.name)), \
                patch.object(D, "command_result", return_value=(True, "")), \
                patch.object(D, "requirements_status", return_value=(True, "")), \
                patch.object(D, "has_payload", return_value=True), \
                patch.object(D, "blender_status", return_value=(True, "")):
            checks = D.check("assets", expected)["checks"]
            pins = next(c for c in checks if c["name"] == "repo-pins")
            self.assertFalse(pins["ok"])
            self.assertIn("main、tools", pins["detail"])


if __name__ == "__main__":
    unittest.main()
