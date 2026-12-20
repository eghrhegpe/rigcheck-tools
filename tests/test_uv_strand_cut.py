"""Controls for geometry-only longitudinal seams and direction-aware island grouping."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_strand_cut as strand


class StrandCutTests(unittest.TestCase):
    def test_open_tube_has_one_longitudinal_path(self):
        for radius in (.1, .3):
            vertices = np.array([[radius * np.cos(angle), height, radius * np.sin(angle)]
                                 for height in range(4) for angle in np.arange(8) * np.pi / 4])
            faces = []
            for index in range(24):
                neighbor = index // 8 * 8 + (index + 1) % 8
                faces.extend([[index, neighbor, index + 8], [neighbor, neighbor + 8, index + 8]])
            faces = np.array(faces)
            distance = 3 - vertices[:, 1]
            growth = {index: np.array([0., -1., 0.]) for index in range(len(faces))}
            cuts = strand.longitudinal(vertices, faces, distance, growth)
            self.assertEqual(len(cuts), 3)
            self.assertTrue(all(right - left == 8 for left, right in cuts))

    def test_overlap_and_direction_block_merging(self):
        points = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
        faces = np.array([[0, 1, 2], [1, 3, 2]])
        growth = {index: np.array([0., -1., 0.]) for index in range(2)}
        triangles = points[faces, :2]
        labels, extra = strand.cluster(points, faces, triangles, growth, 16)
        self.assertEqual(len(set(labels)), 1)
        self.assertEqual(extra, 0)
        growth[1] *= -1
        labels, extra = strand.cluster(points, faces, triangles, growth, 16)
        self.assertEqual(len(set(labels)), 2)
        self.assertAlmostEqual(extra, np.sqrt(2))
        triangles[1, 1] = [0., 0.]
        labels, _ = strand.cluster(points, faces, triangles, growth, .001)
        self.assertEqual(len(set(labels)), 2)

    def test_nonmanifold_edge_rejected(self):
        points = np.eye(5, 3)
        faces = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4]])
        with self.assertRaisesRegex(ValueError, 'non-manifold'):
            strand.longitudinal(points, faces, np.zeros(5), {})

    def test_horizontal_tube_uses_requested_axis(self):
        vertices = np.array([[.1 * np.cos(angle), .1 * np.sin(angle), height]
                             for height in range(4) for angle in np.arange(8) * np.pi / 4])
        faces = []
        for index in range(24):
            neighbor = index // 8 * 8 + (index + 1) % 8
            faces.extend([[index, neighbor, index + 8], [neighbor, neighbor + 8, index + 8]])
        faces = np.array(faces)
        distance = 3 - vertices[:, 2]
        growth = {index: np.array([0., 0., -1.]) for index in range(len(faces))}
        cuts = strand.longitudinal(vertices, faces, distance, growth, axis='z')
        self.assertEqual(len(cuts), 3)
        self.assertTrue(all(right - left == 8 for left, right in cuts))


if __name__ == '__main__':
    unittest.main()
