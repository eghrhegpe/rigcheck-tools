# -*- coding: utf-8 -*-
"""架构治理：UV 策略/修复集群下沉 core，旧路径保持同一模块对象兼容。"""
import unittest


class CoreSharedUVPolicyTest(unittest.TestCase):
    def test_core_modules_are_importable_and_old_paths_alias_them(self):
        pairs = (
            ("uv_chart_merge", "stitch_pair"),
            ("uv_merge_engine", "merge_atlas_charts"),
            ("uv_params", "merge_pipeline_params"),
            ("uv_legalize", "repair_illegal_charts"),
            ("uv_policy", "evaluate_uv_policy"),
            ("uv_minimal_repair", "minimal_repair_uv"),
        )
        import importlib

        for stem, symbol in pairs:
            core_mod = importlib.import_module("core.%s" % stem)
            old_mod = importlib.import_module("tools.uv.%s" % stem)
            self.assertIs(old_mod, core_mod)
            self.assertTrue(callable(getattr(core_mod, symbol)))

    def test_core_modules_do_not_import_legacy_tools_uv(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        for stem in ("uv_chart_merge", "uv_merge_engine", "uv_params",
                     "uv_legalize", "uv_policy", "uv_minimal_repair"):
            src = (root / "core" / ("%s.py" % stem)).read_text(encoding="utf-8")
            self.assertNotIn("tools.uv", src, stem)


if __name__ == "__main__":
    unittest.main()