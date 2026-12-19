"""cleanroom 审计的负控：三类「本机绿、干净检出红」的来源各造一棵违规树。

为什么值得单测：这三类都是**环境偶然**，不是代码 bug——
  ① 第三方 import 没进 requirements（12-13 实测：rtree 让 CI 回归唯一红）
  ② tests/ 里 import 仓内模块却没有 sys.path 自举，只靠 cwd/PYTHONPATH
     （12-13 实测：test_shell_bbox_match 本机绿、干净检出 ModuleNotFoundError）
  ③ import 的仓内模块是 untracked 文件（只在某人的工作树里存在）
它们的共同点是「本机永远抓不到」，所以判据必须能在 tmp 树上被证伪。
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.ci import cleanroom_audit as cr  # noqa: E402


class DepsDeclarationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "requirements-ci.txt").write_text("numpy>=1\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_audit_accepts_aliased_root(self):
        (self.root / "child").mkdir()
        (self.root / "bad.py").write_text("import missing_fixture_dep", encoding="utf-8")
        hits = cr.scan_deps(self.root / "child" / "..")
        self.assertEqual(hits, [{"pkg": "missing_fixture_dep", "at": "bad.py:1"}])

    def test_undeclared_third_party_is_red(self):
        (self.root / "tool.py").write_text("import nosuchpkg\n", encoding="utf-8")
        with mock.patch.object(cr, "ALLOW_EXTERNAL", {}):
            hits = cr.scan_deps(self.root)
        self.assertEqual([h["pkg"] for h in hits], ["nosuchpkg"], hits)

    def test_declared_package_is_green(self):
        (self.root / "tool.py").write_text("import nosuchpkg\n", encoding="utf-8")
        (self.root / "requirements-ci.txt").write_text("nosuchpkg>=1\n", encoding="utf-8")
        with mock.patch.object(cr, "ALLOW_EXTERNAL", {}):
            self.assertEqual(cr.scan_deps(self.root), [])

    def test_alias_maps_to_distribution_name(self):
        """`import yaml` 声明的名字是 pyyaml —— 不认别名就会把合法件报成红。"""
        (self.root / "tool.py").write_text("import yaml\n", encoding="utf-8")
        (self.root / "requirements-ci.txt").write_text("pyyaml>=6\n", encoding="utf-8")
        with mock.patch.object(cr, "ALLOW_EXTERNAL", {}):
            self.assertEqual(cr.scan_deps(self.root), [])

    def test_allow_list_exempts_with_reason(self):
        (self.root / "tool.py").write_text("import blender_addon\n", encoding="utf-8")
        with mock.patch.object(cr, "ALLOW_EXTERNAL", {"blender_addon": "Blender 插件，非 pip"}):
            self.assertEqual(cr.scan_deps(self.root), [])

    def test_local_module_is_not_third_party(self):
        (self.root / "helper.py").write_text("X = 1\n", encoding="utf-8")
        (self.root / "tool.py").write_text("from helper import X\n", encoding="utf-8")
        with mock.patch.object(cr, "ALLOW_EXTERNAL", {}):
            self.assertEqual(cr.scan_deps(self.root), [])


class TestBootstrapTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "tests").mkdir()
        (self.root / "fam").mkdir()
        (self.root / "fam" / "fam_mod.py").write_text("Y = 1\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_test_without_bootstrap_is_red(self):
        """裸顶层名（`import fam_mod`）在 testrun 下靠别人塞的族路径才过，直跑就崩。"""
        (self.root / "tests" / "test_a.py").write_text(
            "import fam_mod\n", encoding="utf-8")
        hits = cr.scan_test_bootstrap(self.root)
        self.assertEqual([h["file"] for h in hits], ["tests/test_a.py"], hits)

    def test_package_path_needs_no_bootstrap(self):
        """`from fam.fam_mod import` 是包路径：testrun 的 PYTHONPATH=ROOT 已覆盖。"""
        (self.root / "tests" / "test_a.py").write_text(
            "from fam.fam_mod import Y\n", encoding="utf-8")
        self.assertEqual(cr.scan_test_bootstrap(self.root), [])

    def test_test_with_bootstrap_is_green(self):
        (self.root / "tests" / "test_a.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parent.parent))\n"
            "from fam.fam_mod import Y\n", encoding="utf-8")
        self.assertEqual(cr.scan_test_bootstrap(self.root), [])

    def test_stdlib_only_test_is_green(self):
        (self.root / "tests" / "test_b.py").write_text("import json\n", encoding="utf-8")
        self.assertEqual(cr.scan_test_bootstrap(self.root), [])


class UntrackedTest(unittest.TestCase):
    def test_module_missing_from_head_is_red(self):
        """import 的仓内件不在 HEAD 里 → 别人 clone 下来必崩。用假 tracked 名单证伪。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "ghost.py").write_text("Z = 1\n", encoding="utf-8")
        (root / "user.py").write_text("from ghost import Z\n", encoding="utf-8")
        hits = cr.scan_untracked(root, tracked={"user.py"})
        self.assertEqual([h["mod"] for h in hits], ["ghost"], hits)
        self.assertEqual(cr.scan_untracked(root, tracked={"user.py", "ghost.py"}), [])


class LiveTreeTest(unittest.TestCase):
    def test_live_tree_is_clean(self):
        self.assertEqual(cr.scan_deps(HERE), [], "真树有未声明的第三方 import")
        self.assertEqual(cr.scan_test_bootstrap(HERE), [], "真树有缺路径自举的测试")


if __name__ == "__main__":
    unittest.main()
