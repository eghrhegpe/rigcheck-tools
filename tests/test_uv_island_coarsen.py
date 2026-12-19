"""Checks for merge candidate connectivity and rejection."""
from pathlib import Path
import sys
import unittest
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uv import uv_island_coarsen as tool


class CoarsenTests(unittest.TestCase):
    def setUp(self):
        self.f = np.array([[0, 1, 2], [2, 1, 3], [2, 3, 4], [4, 3, 5]])
        self.t = np.array([[0., 0], [1, 0], [0, 1], [1, 1], [0, 2], [1, 2]])[self.f]
        self.t[[1, 3]] += 3

    def test_bridge(self):
        v, f = tool.joined_mesh(self.f, self.t, [0, 2], [1, 3], [1, 2])
        np.testing.assert_array_equal(v[f], self.f[[0, 2, 1, 3]])
        self.assertEqual(len(v), 8)

    def test_full(self):
        v, f = tool.joined_mesh(self.f, self.t, [0, 2], [1, 3])
        self.assertEqual(len(v), 6)

    def test_reject_fold(self):
        self.t[1] = self.t[0]
        self.assertFalse(tool.panels.acceptable(np.ones(2), self.t[:2], 2.))

    def test_keep_area(self):
        self.assertAlmostEqual(tool.area(self.t), 4.)
        self.assertAlmostEqual(tool.area(self.t * 2), 16.)

    def test_same_edge_winding_hidden_by_slit(self):
        v = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
        self.assertTrue(tool.winding_ok(v, self.f[:2], self.t[:2]))
        reversed_face = np.array([[0, 1, 2], [1, 2, 3]])
        self.assertFalse(tool.winding_ok(v, reversed_face, self.t[:2]))


if __name__ == '__main__':
    unittest.main()
