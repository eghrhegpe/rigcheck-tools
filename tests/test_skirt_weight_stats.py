"""test_skirt_weight_stats.py — 统计器本身的正确性（不靠业务断言碰运气）

背景：BindingGate 曾把 thigh 质量累计写进顶点循环，每点被重置，cloth_long 的 932.7 报成 0.1。
这类 bug 只能由统计器单元测试拦住。
"""
import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "skirt"))
import skirt_binding_gate as g  # noqa: E402


class SumMass(unittest.TestCase):
    def test_accumulates_across_vertices(self):
        rows = [[("DEF-thigh.L", 0.4)], [("DEF-thigh.L", 0.6)]]
        self.assertAlmostEqual(g.sum_mass(rows, "DEF-thigh.L"), 1.0, places=9)

    def test_empty_rows(self):
        self.assertEqual(g.sum_mass([], "DEF-thigh.L"), 0.0)
        self.assertEqual(g.sum_mass([[], []], "DEF-thigh.L"), 0.0)

    def test_zero_weights_count_as_zero(self):
        rows = [[("DEF-thigh.L", 0.0)], [("DEF-thigh.L", 0.5)]]
        self.assertAlmostEqual(g.sum_mass(rows, "DEF-thigh.L"), 0.5, places=9)

    def test_prefix_is_exclusive(self):
        rows = [[("DEF-thigh.L", 0.3), ("DEF-thigh.R", 0.2), ("SKIRT-0-1", 0.5)]]
        self.assertAlmostEqual(g.sum_mass(rows, "DEF-thigh.L"), 0.3, places=9)
        self.assertAlmostEqual(g.sum_mass(rows, "DEF-thigh."), 0.5, places=9)
        self.assertAlmostEqual(g.sum_mass(rows, "SKIRT-"), 0.5, places=9)

    def test_multi_mesh_accumulation(self):
        mesh_a = [[("DEF-thigh.L", 0.25)], [("DEF-thigh.L", 0.25)]]
        mesh_b = [[("DEF-thigh.L", 0.5)]]
        self.assertAlmostEqual(g.sum_mass(mesh_a + mesh_b, "DEF-thigh.L"), 1.0, places=9)
