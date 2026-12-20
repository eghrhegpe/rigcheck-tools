# -*- coding: utf-8 -*-
"""架构治理：出图版式/用量台账/骨架健康/手部视图/权重交叉共享实现下沉 core。"""
import unittest


class CoreSharedToolsTest(unittest.TestCase):
    def test_imports_and_old_forwarding(self):
        from core import sheet, sheet_usage, rig_health, hand_views, weight_cross
        from tools.viewer import sheet as S, sheet_usage as SU
        from tools.rig import rig_health as RH
        from hand import hand_views as HV
        from tools.weight import weight_cross as WC
        self.assertIs(S.layout_grid, sheet.layout_grid)
        self.assertIs(SU.summarize, sheet_usage.summarize)
        self.assertIs(RH.health_issues, rig_health.health_issues)
        self.assertIs(HV.part_matrix, hand_views.part_matrix)
        self.assertIs(WC.main, weight_cross.main)

    def test_usage_summary_pure(self):
        from core import sheet_usage
        s = sheet_usage.summarize([
            {"caller": "a", "mode": "grid", "ts": "2026-01-01"},
            {"caller": "a", "mode": "single", "ts": "2026-01-02"},
        ])
        self.assertEqual(s["total"], 2)
        self.assertEqual(s["by_caller"]["a"]["calls"], 2)
        self.assertEqual(s["last"], "2026-01-02")


if __name__ == "__main__":
    unittest.main()
