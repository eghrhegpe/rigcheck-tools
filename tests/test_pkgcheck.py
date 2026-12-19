# -*- coding: utf-8 -*-
"""test_pkgcheck.py — 「干净环境能装能跑」的自检契约。

读 README 的快速开始，最怕的是命令和仓库状态脱节（2026-12-13 实测：干净 venv 里
`rigcheck --help` 因缺 numpy 直接崩，而 README 写着「numpy 可选」）。pkgcheck 把这组
事实变成一条可跑的命令，改 README 或改打包就当场红。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "core"))

from pkgcheck import self_check   # noqa: E402


class TestSelfCheck(unittest.TestCase):

    def test_repo_is_green(self):
        rep = self_check(HERE)
        failing = [c for c in rep["checks"] if not c["ok"]]
        self.assertEqual(failing, [], f"仓库自检红项：{failing}")
        self.assertEqual(rep["verdict"], "PASS")
        ids = {c["id"] for c in rep["checks"]}
        for need in ("pyproject.deps", "console.entry", "demo.sha", "demo.run",
                     "readme.demo_cmd", "readme.run_cmd", "license.file"):
            self.assertIn(need, ids)

    def test_declared_license_without_file_is_red(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "pyproject.toml").write_text(
                '[project]\nname="x"\nversion="0"\ndependencies=["numpy>=1.24"]\n'
                'license={text="MIT"}\n', encoding="utf-8")
            (root / "README.md").write_text(
                "rigcheck quickcheck fixtures/demo/demo_bad_rig.glb\n", encoding="utf-8")
            rep = self_check(root)
            row = [c for c in rep["checks"] if c["id"] == "license.file"][0]
            self.assertFalse(row["ok"])

    def test_missing_numpy_dep_is_red(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "pyproject.toml").write_text(
                '[project]\nname="x"\nversion="0"\ndependencies=[]\n', encoding="utf-8")
            rep = self_check(root)
            dep = [c for c in rep["checks"] if c["id"] == "pyproject.deps"][0]
            self.assertFalse(dep["ok"])

    def test_readme_without_demo_line_is_red(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "pyproject.toml").write_text(
                '[project]\nname="x"\nversion="0"\ndependencies=["numpy>=1.24"]\n',
                encoding="utf-8")
            (root / "README.md").write_text("# 空\n", encoding="utf-8")
            rep = self_check(root)
            row = [c for c in rep["checks"] if c["id"] == "readme.demo_cmd"][0]
            self.assertFalse(row["ok"])

    def test_demo_sha_mismatch_is_red(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "fixtures" / "demo").mkdir(parents=True)
            (root / "fixtures" / "demo" / "demo_bad_rig.glb").write_bytes(b"not a glb")
            (root / "fixtures" / "demo" / "demo_manifest.json").write_text(
                json.dumps({"sha256": "0" * 64}), encoding="utf-8")
            rep = self_check(root)
            row = [c for c in rep["checks"] if c["id"] == "demo.sha"][0]
            self.assertFalse(row["ok"])


class TestVenvOptIn(unittest.TestCase):

    def test_default_has_no_venv_checks(self):
        # 默认不带 --venv：干净 venv 要联网装 numpy，不能让它成为离线环境的硬门槛
        rep = self_check(HERE)
        self.assertFalse([c for c in rep["checks"] if c["id"].startswith("venv.")])

    @unittest.skipUnless(os.environ.get("PKGCHECK_VENV") == "1",   # skip-until: 2026-12-31（要联网装 numpy；离线环境下默认不跑，不是永久静默）
                         "真建 venv 需联网，设 PKGCHECK_VENV=1 才跑")
    def test_venv_install_and_help(self):
        r = subprocess.run([sys.executable, str(HERE / "run.py"), "pkgcheck", "--venv"],
                           cwd=str(HERE.parent), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("venv.help", r.stdout)


class TestCli(unittest.TestCase):

    def _isolated_entry(self, with_checkout, *, gbk=False):
        # 只复制安装入口；故意不复制源码树中的 proc_io 等模块。
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tools = root / "tools"
            entry = tools / "rigcheck_cli" / "__init__.py"
            entry.parent.mkdir(parents=True)
            shutil.copyfile(HERE / "rigcheck_cli" / "__init__.py", entry)
            if with_checkout:
                (tools / "run.py").write_text(
                    "import json, sys\nprint(json.dumps(sys.argv[1:]))\nraise SystemExit(1)\n",
                    encoding="utf-8")
            cmd = [sys.executable, "-I"]
            if gbk:
                cmd += ["-c", "import runpy, sys; sys.stderr.reconfigure(encoding='gbk'); "
                        "runpy.run_path(sys.argv[1], run_name='__main__')"]
            return subprocess.run(
                [*cmd, str(entry), "quickcheck", "model with spaces.glb"],
                cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_console_bootstrap_forwards_args_and_exit_code(self):
        r = self._isolated_entry(with_checkout=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stderr, "")
        self.assertEqual(json.loads(r.stdout), ["quickcheck", "model with spaces.glb"])

    def test_console_without_checkout_explains_editable_install(self):
        r = self._isolated_entry(with_checkout=False)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("pip install -e", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_missing_checkout_emits_utf8_on_gbk_host(self):
        r = self._isolated_entry(with_checkout=False, gbk=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("找不到 run.py", r.stderr)
        self.assertIn("pip install -e .", r.stderr)

    def test_run_py_subcommand(self):
        r = subprocess.run([sys.executable, str(HERE / "run.py"), "pkgcheck"],
                           cwd=str(HERE.parent), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("pkgcheck", r.stdout)
        self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
