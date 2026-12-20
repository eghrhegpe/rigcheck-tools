"""Controls for preserving seams and splitting nonlocal conflicts."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_island_retry as retry


class IslandTests(unittest.TestCase):
    def setUp(self):
        self.v = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0], [1., 1, 0]])
        self.f = np.array([[0, 1, 2], [2, 1, 3]])
        self.layout = self.v[self.f, :2]

    def test_clean(self):
        self.assertEqual(retry.partition(self.v, self.f, self.layout), [{0, 1}])

    def test_seam(self):
        self.layout[1] += 2
        self.assertEqual(len(retry.partition(self.v, self.f, self.layout)), 2)

    def test_fold(self):
        self.layout[1, 2] = [0, 0]
        uv, ft = retry.separate(self.v, self.f, self.layout, [[0, 1]])
        self.assertEqual(len(retry.groups(self.f, ft)), 2)
        np.testing.assert_array_equal(uv[ft], self.layout)

    def test_winding_twice(self):
        v = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0], [-1., 0, 0],
                      [0., -1, 0], [1., 0, 1], [0., 1, 1]])
        f = np.array([[0, i, i + 1] for i in range(1, 6)])
        pieces = retry.partition(v, f, v[f, :2])
        self.assertFalse(any({0, 4} <= group for group in pieces))
        self.assertEqual(len(pieces), 2)


if __name__ == '__main__':
    unittest.main()
