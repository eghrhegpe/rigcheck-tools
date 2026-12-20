# -*- coding: utf-8 -*-
"""架构治理：穿透判据与权重层契约下沉 core，旧路径显式转发。"""
import unittest


class CoreSharedContractsTest(unittest.TestCase):
    def test_imports_and_old_forwarding(self):
        from core import mesh_penetration_util as pen, weight_bind_contract as wbc
        from mesh import mesh_penetration_util as old_pen
        from tools.weight import weight_bind_contract as old_wbc
        self.assertIs(old_pen.verdict, pen.verdict)
        self.assertIs(old_pen.build_links, pen.build_links)
        self.assertIs(old_wbc.audit, wbc.audit)
        self.assertIs(old_wbc.constrain, wbc.constrain)
        self.assertIs(old_wbc.trace_part, wbc.trace_part)

    def test_penetration_verdict_skips_unmeasured(self):
        from core import mesh_penetration_util as pen
        verdict, detail = pen.verdict([], n_links=0)
        self.assertEqual(verdict, "SKIP")
        self.assertIn("件间无贴合面", detail["reason"])
        verdict, detail = pen.verdict([], n_links=3, n_hair_pieces=1, n_hair_links=1)
        self.assertEqual(verdict, "SKIP")
        self.assertIn("没有成功执行", detail["reason"])

    def test_weight_contract_constrain_and_audit(self):
        from core import weight_bind_contract as wbc
        plan = [[("a", 2.0), ("b", 1.0), ("c", 0.0), ("x", 9.0)]]
        out = wbc.constrain(plan, {"a", "b"}, limit=1)
        self.assertEqual(out, [[("a", 1.0)]])
        self.assertEqual(wbc.constrain([[("a", 1.0)]], set(), limit=2), [[]])
        rep = wbc.audit([[( "a", 1.0), ("x", 2.0)]], {"a"})
        self.assertEqual(rep["illegal"], {"x": 1})
        self.assertEqual(rep["zero"], 0)
        self.assertEqual(rep["off_sum"], 0)


if __name__ == "__main__":
    unittest.main()