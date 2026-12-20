# -*- coding: utf-8 -*-
"""架构治理：rig/body 共享实现下沉 core，旧路径保持同一模块对象兼容。"""
import unittest


class CoreSharedRigTest(unittest.TestCase):
    def test_core_modules_are_importable_and_old_paths_alias_them(self):
        import importlib

        pairs = (
            ("rig_name_map", "map_names"),
            ("rig_fix_joints_sym", "check"),
        )
        for stem, symbol in pairs:
            core_mod = importlib.import_module("core.%s" % stem)
            old_mod = importlib.import_module("tools.rig.%s" % stem)
            self.assertIs(old_mod, core_mod)
            self.assertTrue(callable(getattr(core_mod, symbol)))
        # body_metrics 顶层依赖 bpy；本机无 bpy 时只核对路径与别名声明，不执行导入
        from importlib.util import find_spec
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        self.assertIsNotNone(find_spec("core.body_metrics"))
        shim = (root / "tools" / "body" / "body_metrics.py").read_text(encoding="utf-8")
        self.assertIn("core.body_metrics", shim)

    def test_core_modules_do_not_import_tools(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        for stem in ("rig_name_map", "rig_fix_joints_sym", "body_metrics"):
            src = (root / "core" / ("%s.py" % stem)).read_text(encoding="utf-8")
            self.assertNotIn("from tools", src, stem)
            self.assertNotIn("import tools", src, stem)


if __name__ == "__main__":
    unittest.main()