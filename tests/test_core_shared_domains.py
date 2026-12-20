# -*- coding: utf-8 -*-
"""架构治理：领域共享分类/拆分/审计模块下沉 core，旧路径保持同一模块对象兼容。"""
import unittest


class CoreSharedDomainsTest(unittest.TestCase):
    def test_core_modules_are_importable_and_old_paths_alias_them(self):
        import importlib

        pairs = (
            ("shot_classify", "shot.shot_classify"),
            ("split_dispatch", "split.split_dispatch"),
            ("split_gate", "split.split_gate"),
            ("tex_audit", "tex.tex_audit"),
            ("mesh_selfint_peek", "mesh.mesh_selfint_peek"),
        )
        for stem, old in pairs:
            core_mod = importlib.import_module("core.%s" % stem)
            old_mod = importlib.import_module(old)
            self.assertIs(old_mod, core_mod)
        # seam_slip 顶层依赖 bpy；本机无 bpy 时只核对路径与别名声明，不执行导入
        from importlib.util import find_spec
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        self.assertIsNotNone(find_spec("core.seam_slip"))
        shim = (root / "seam" / "seam_slip.py").read_text(encoding="utf-8")
        self.assertIn("core.seam_slip", shim)

    def test_core_modules_do_not_import_domain_packages(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        for stem in ("shot_classify", "split_dispatch", "split_gate",
                     "seam_slip", "mesh_selfint_peek", "tex_audit"):
            src = (root / "core" / ("%s.py" % stem)).read_text(encoding="utf-8")
            for forbidden in ("from tools", "import tools", "from shot", "from split",
                              "from seam", "from mesh", "from tex"):
                self.assertNotIn(forbidden, src, "%s: %s" % (stem, forbidden))


if __name__ == "__main__":
    unittest.main()