# -*- coding: utf-8 -*-
"""fast 层门禁的「可读性 + 不全量重算」回归测试（2026-12-17）。

背景：pre-push 的 toollint --tier fast 只打数量/前 3 个名字，也不带修法，
scripts-increment 连名字都不打；另有一个连带 bug：族目录混进一个不合前缀件
时整个族被排除出 _script_refs 扫描，把正常脚本误报成「新增未收编」。

这里钉住：
  1. 失败摘要必须给出**全部**涉事条目和可执行的修法关键字（不截断）；
  2. 一个杂件不能把同族其它脚本的引用扫描一起拖下水。
"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import toollint


class TestTierVerdictMessages(unittest.TestCase):
    def test_family_stray_lists_all_and_fix(self):
        stray = ["rig/bind_semantics.py", "weight/bind_contract.py",
                 "viewer/vertex_correspondence.py", "skirt/dump_coords.py"]
        res = {"skipped": "", "error": "", "stray": stray, "dup_boot": [],
               "boot_before_doc": [], "f821": [], "checked": 1}
        rc, msg = toollint._tier_verdict("check_family_health", res)
        self.assertEqual(rc, 1)
        for s in stray:
            self.assertIn(s, msg, "族目录越界名单不许截断")
        self.assertIn("git mv", msg, "要给出改名修法")

    def test_index_lists_all_missing_and_command(self):
        missing = ["devcheck", "rig_bind_semantics", "weight_bind_contract",
                   "viewer_vertex_correspondence"]
        res = ("016-tool_index.md", ["x"] * 10, missing, [])
        rc, msg = toollint._tier_verdict("check_index", res)
        self.assertEqual(rc, 1)
        for s in missing:
            self.assertIn(s, msg, "未挂名单不许截断")
        self.assertIn("table --write", msg)

    def test_index_coverage_lists_missing(self):
        missing = ["a.py", "b.py", "c.py", "d.py"]
        res = {"skipped": "", "error": "", "n_scripts": 10, "missing": missing}
        rc, msg = toollint._tier_verdict("check_index_coverage", res)
        self.assertEqual(rc, 1)
        for s in missing:
            self.assertIn(s, msg)
        self.assertIn("table --write", msg)

    def test_catalog_hint_covers_missing_and_noncanonical(self):
        res = {"error": "", "n_scripts": 3, "missing": [], "extra": ["old.py"],
               "noncanonical": True}
        rc, msg = toollint._tier_verdict("check_index_coverage", res)
        self.assertEqual(rc, 1)
        self.assertIn("old.py", msg)
        self.assertIn("script_inventory.py --write-catalog", msg)
        self.assertNotIn("table --write", msg)
        res["missing"] = ["new.py"]
        rc, msg = toollint._tier_verdict("check_index_coverage", res)
        self.assertEqual(rc, 1)
        self.assertIn("new.py", msg)
        self.assertIn("old.py", msg)
        self.assertIn("script_inventory.py --write-catalog", msg)

    def test_scripts_increment_names_the_scripts(self):
        res = {"skipped": "", "error": "", "new_unregistered": ["breadth_manifest", "devcheck"],
               "stock_unregistered": ["face_crop", "uv_iris_px"]}
        rc, msg = toollint._tier_verdict("check_scripts_increment", res)
        self.assertEqual(rc, 1)
        self.assertIn("breadth_manifest", msg)
        self.assertIn("devcheck", msg)
        self.assertIn("TOOLS", msg, "要给出收编入口")


class TestScriptRefsPartialFamily(unittest.TestCase):
    """族目录混入杂件时，同族合规脚本的 import 仍要被引用扫描看见。"""

    def test_stray_does_not_hide_sibling_refs(self):
        with tempfile.TemporaryDirectory(prefix="refs_") as td:
            root = Path(td)
            fam = root / "fam"
            fam.mkdir()
            (fam / "fam_a.py").write_text("import helper\n", encoding="utf-8")
            (fam / "fam_b.py").write_text("X = 1\n", encoding="utf-8")
            (fam / "other.py").write_text("Y = 2\n", encoding="utf-8")
            refs = toollint._script_refs(root)
            self.assertIn("fam_a", refs, "整族不许因一个杂件被排除")
            self.assertIn("helper", refs["fam_a"])


if __name__ == "__main__":
    unittest.main()