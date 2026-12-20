# -*- coding: utf-8 -*-
"""ren_film 离线成片脚本的规则层：语法可解析 + 模块 docstring + 仅 blender 入口依赖 bpy。"""
import ast
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
REN = HERE / "ren_film"


class RenFilmContractTest(unittest.TestCase):
    def test_scripts_compile_and_document(self):
        files = sorted(p for p in REN.glob("*.py") if p.name != "__init__.py")
        self.assertTrue(files)
        for p in files:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(p))
            self.assertTrue(ast.get_docstring(tree), f"{p.name} 缺少模块 docstring")
            self.assertTrue(src.strip(), f"{p.name} 为空")

    def test_bpy_only_in_blender_entries(self):
        for name in ("ren_pose.py", "source.py"):
            self.assertIn("import bpy", (REN / name).read_text(encoding="utf-8"))
        for name in ("chapters.py", "episode.py", "film.py", "promo.py"):
            self.assertNotIn("import bpy", (REN / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
