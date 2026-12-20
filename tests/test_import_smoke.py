# -*- coding: utf-8 -*-
"""import_smoke 的负控（12-13，Gate A 的「导入可达性」半边）。

AST 能证明「写了 import」，不能证明「导得进」。本测试造三种最小包：
好的 / 坏的 / 依赖 bpy 的，确认判据分别给 OK / FAIL / SKIP。
"""
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.ci import import_smoke as ism  # noqa: E402

HERE = Path(__file__).resolve().parent.parent


class ImportSmokeTest(unittest.TestCase):

    def _mk(self, root: Path, name: str, body: str = ""):
        d = root / name
        d.mkdir()
        (d / "__init__.py").write_text(body, encoding="utf-8")
        return name

    def test_good_broken_bpy_are_classified(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        tag = uuid.uuid4().hex[:8]
        good = self._mk(root, f"good_pkg_{tag}", "X = 1\n")
        bad = self._mk(root, f"bad_pkg_{tag}", "import no_such_dep_xyz\n")
        bpy = self._mk(root, f"bpy_pkg_{tag}", "import bpy\n")
        saved = list(sys.path)
        try:
            rep = ism.scan(root)
        finally:
            sys.path[:] = saved
        oks = [p for p in rep["ok"] if p.startswith(f"good_pkg_{tag}")]
        fails = [f["pkg"] for f in rep["fail"]]
        skips = [s["pkg"] for s in rep["skip"]]
        self.assertEqual(oks, [good])
        self.assertIn(bad, fails)
        self.assertIn(bpy, skips)

    def test_nested_package_is_discovered_and_checked(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        tag = "nestedpkg_" + uuid.uuid4().hex[:8]
        self._mk(root, tag, "X = 1\n")
        sub = root / tag / "sub"
        sub.mkdir()
        (sub / "__init__.py").write_text("import no_such_dep_nested\n", encoding="utf-8")
        saved = list(sys.path)
        try:
            rep = ism.scan(root)
        finally:
            sys.path[:] = saved
        self.assertIn(f"{tag}.sub", [f["pkg"] for f in rep["fail"]])
        self.assertIn(tag, rep["ok"])

    def test_live_tree_includes_nested_packages(self):
        saved = list(sys.path)
        try:
            rep = ism.scan(HERE)
        finally:
            sys.path[:] = saved
        self.assertIn("tools.uv", rep["ok"])
        self.assertIn("infrastructure.lint", rep["ok"])

    def test_broken_error_names_the_missing_module(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        tag = uuid.uuid4().hex[:8]
        self._mk(root, f"bad2_{tag}", "import no_such_dep_abc\n")
        saved = list(sys.path)
        try:
            rep = ism.scan(root)
        finally:
            sys.path[:] = saved
        err = next(f for f in rep["fail"] if f["pkg"].startswith(f"bad2_{tag}"))
        self.assertIn("no_such_dep_abc", err["err"])

    def test_live_tree_has_no_fail(self):
        saved = list(sys.path)
        try:
            rep = ism.scan(HERE)
        finally:
            sys.path[:] = saved
        self.assertEqual(rep["fail"], [], rep["fail"])
        self.assertGreaterEqual(len(rep["ok"]), 20)


if __name__ == "__main__":
    unittest.main()
