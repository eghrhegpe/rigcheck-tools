"""cleanroom A1 必须认 pyproject 的 dependencies（不只 requirements*.txt）。

背景：pkgcheck 在 3.10 上回退 `import tomli`，声明在 pyproject 的 marker 依赖里，
但 cleanroom_audit 只扫 requirements*.txt → CI 干净检出判「第三方 import 未声明」。
修法是让 A1 也读 pyproject，而不是把 tomli 塞进 ALLOW_EXTERNAL（那会绕过真正的声明检查）。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from infrastructure.ci import cleanroom_audit as CA


def _mkroot(pyproject: str | None, reqs: str | None, body: str) -> Path:
    d = Path(tempfile.mkdtemp())
    if pyproject is not None:
        (d / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    if reqs is not None:
        (d / "requirements.txt").write_text(reqs, encoding="utf-8")
    (d / "a.py").write_text(body, encoding="utf-8")
    return d


class TestDeclared(unittest.TestCase):

    def test_pyproject_dependency_counts_as_declared(self):
        root = _mkroot(
            '[project]\ndependencies = ["tomli>=2 ; python_version < \'3.11\'"]\n',
            None, "import tomli\n")
        self.assertEqual(CA.scan_deps(root), [])

    def test_pyproject_missing_dependency_is_reported(self):
        root = _mkroot('[project]\ndependencies = ["numpy>=1.24"]\n', None, "import tomli\n")
        hits = CA.scan_deps(root)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["pkg"], "tomli")

    def test_no_declaration_anywhere_is_reported(self):
        root = _mkroot(None, None, "import tomli\n")
        self.assertEqual(len(CA.scan_deps(root)), 1)

    def test_requirements_still_works(self):
        root = _mkroot(None, "tomli>=2\n", "import tomli\n")
        self.assertEqual(CA.scan_deps(root), [])

    def test_marker_and_extras_stripped(self):
        root = _mkroot(
            '[project]\ndependencies = ["requests[socks]==2.31.0 ; python_version >= \'3.8\'"]\n',
            None, "import requests\n")
        self.assertEqual(CA.scan_deps(root), [])

    def test_broken_pyproject_does_not_crash(self):
        root = _mkroot("[project\nthis is not toml\n", None, "import tomli\n")
        hits = CA.scan_deps(root)   # 解析失败按「没声明」处理，不抛
        self.assertEqual(len(hits), 1)


if __name__ == "__main__":
    unittest.main()
