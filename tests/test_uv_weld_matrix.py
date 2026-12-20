# -*- coding: utf-8 -*-
"""tests for tools/uv/uv_weld_matrix.py — A0–C1 矩阵运行器纯逻辑。"""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.uv import uv_weld_matrix as M


def grids(gap=2.0):
    nx, ny, half = 8, 3, 4
    V = np.array([[i * 0.05, j * 0.05, 0.0] for j in range(ny + 1) for i in range(nx + 1)], float)
    vid = lambda i, j: j * (nx + 1) + i
    VT = []; lvt = {}; rvt = {}
    for i in range(half + 1):
        for j in range(ny + 1):
            lvt[(i, j)] = len(VT); VT.append([i, j])
    for i in range(half, nx + 1):
        for j in range(ny + 1):
            rvt[(i, j)] = len(VT); VT.append([i + half + gap, j])
    VT = np.array(VT, float)
    F = []; FT = []
    def quad(f, t):
        F.extend([[f[0], f[1], f[2]], [f[0], f[2], f[3]]])
        FT.extend([[t[0], t[1], t[2]], [t[0], t[2], t[3]]])
    for i in range(half):
        for j in range(ny):
            quad([vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)],
                 [lvt[(i, j)], lvt[(i + 1, j)], lvt[(i + 1, j + 1)], lvt[(i, j + 1)]])
    for i in range(half, nx):
        for j in range(ny):
            quad([vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)],
                 [rvt[(i, j)], rvt[(i + 1, j)], rvt[(i + 1, j + 1)], rvt[(i, j + 1)]])
    cut = [(vid(half, j), vid(half, j + 1)) for j in range(ny)]
    return V, VT, F, FT, cut


class TestMatrix(unittest.TestCase):
    def test_full_matrix_on_small_cut(self):
        V, VT, F, FT, cut = grids()
        summary = M.run_matrix(V, VT, F, FT, cut)
        rows = {r["experiment"]: r for r in summary["experiments"]}
        self.assertEqual(set(rows), {"A0", "A1", "A2", "B1", "B2", "B3", "B4", "B5", "C1"})
        self.assertEqual(summary["cut_length_mm"], 150.0)  # 3 edges × 50mm
        self.assertEqual(summary["short_cut_edges"], 3)    # 总长不足 191mm 时取全链
        for name in ("A0", "A1", "A2"):
            self.assertEqual(rows[name]["status"], "LEGAL_UNCHANGED", rows[name])
            self.assertTrue(rows[name]["legal"])
        self.assertLess(rows["A1"]["delta_max"], 1e-8)
        self.assertLess(rows["A2"]["delta_max"], 1e-8)
        for name in ("B1", "B2", "B3", "B4", "B5", "C1"):
            self.assertEqual(rows[name]["status"], "WELDED", rows[name])
            self.assertTrue(rows[name]["legal"])
            self.assertEqual(rows[name]["final_audit"]["overlaps"], 0)
            self.assertEqual(rows[name]["final_audit"]["flipped"], 0)
        md = M.fmt_table(summary)
        self.assertIn("| A0 | 150.0 |", md)
        self.assertIn("| C1 | 150.0 |", md)

    def test_prefix_cut_by_length_respects_target_and_order(self):
        V = np.array([[0, 0, 0], [0.1, 0, 0], [0.2, 0, 0], [0.3, 0, 0]], float)  # 100mm/edge
        cut = [(0, 1), (1, 2), (2, 3)]
        out, mm = M.prefix_cut_by_length(V, cut, 191.0)
        self.assertEqual(out, [(0, 1), (1, 2)])
        self.assertAlmostEqual(mm, 200.0, places=6)

    def test_unknown_experiment_rejected(self):
        V, VT, F, FT, cut = grids()
        with self.assertRaises(ValueError):
            M.run_matrix(V, VT, F, FT, cut, experiments=["Z9"])

    def test_unknown_option_rejected(self):
        V, VT, F, FT, cut = grids()
        with self.assertRaises(TypeError):
            M.run_matrix(V, VT, F, FT, cut, bogus_option=1)
        with self.assertRaises(TypeError):
            M.run_experiment(V, VT, F, FT, cut, "A0", bogus_option=1)


if __name__ == "__main__":
    unittest.main()
