"""负控：布局混放、空壳仓、LFS 指针、旧 Blender 与跨仓漂移不能判就绪。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import devcheck as D


class DevcheckTests(unittest.TestCase):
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

    def test_checks_the_chosen_executable_not_bpy(self):
        with patch.object(D, "try_find", return_value="picked-blender"), patch.object(D, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "Blender 4.3.2\n", "")
            self.assertFalse(D.blender_status()[0])
            run.assert_called_with(["picked-blender", "--version"])
            run.return_value = subprocess.CompletedProcess([], 0, "Blender 5.2.5\n", "")
            self.assertTrue(D.blender_status()[0])
            run.return_value = subprocess.CompletedProcess([], 0, "not Blender\n", "")
            self.assertFalse(D.blender_status()[0])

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
