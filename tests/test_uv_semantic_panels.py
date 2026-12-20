"""Geometry-only UV selection controls; no Blender required."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_part_regions as parts
from tools.uv import uv_semantic_panels as panels


def strip(bottom, top, radius, axis=1):
    rings = []
    for height, scale in [(bottom, radius), ((bottom + top) / 2, radius * .9), (top, radius * .8)]:
        for angle in np.arange(24) * np.pi / 12:
            rings.append([scale * np.cos(angle), height, scale * np.sin(angle)])
    vertices = np.array(rings)
    if axis == 2:
        vertices = vertices[:, [0, 2, 1]]
        vertices[:, 1] += .75
    faces = []
    for index in range(48):
        other = index // 24 * 24 + (index + 1) % 24
        faces.extend([[index, other, index + 24], [other, other + 24, index + 24]])
    return np.vstack([vertices, [0, 0, -.5], [0, 1, .5]]), np.array(faces)


class PanelTests(unittest.TestCase):
    def test_body_zones(self):
        for args, expected in [((.4, .6, .2), 'skirt'), ((-.4, .4, .04, 2), 'sleeve'),
                               ((.8, .95, .1), 'other')]:
            vertices, faces = strip(*args)
            adjacent = panels.metrics.build_edges(faces)[1]
            regions, hidden = panels.regions(vertices, faces, adjacent)
            self.assertIn(expected, regions)
            self.assertEqual(bool(hidden.any()), expected != 'other')
            moved, _ = panels.regions(vertices * 100 + 7, faces, adjacent)
            np.testing.assert_array_equal(regions, moved)

    def test_shared_part_classifier_preserves_bounds_and_overlays(self):
        bands = ((.05,.10,.5),(.08,.55,.5),(.74,.80,.08),
                 (.72,.76,.5),(.45,.55,.5),(.50,.55,.5))
        vertices = np.array([[0.,0.,0.],[1.,1.,1.]] +
                            [point for lo,hi,z in bands
                             for point in ((.2,lo,z),(.3,hi,z),(.2,hi,z+.02))])
        faces = np.arange(2,len(vertices)).reshape(-1,3)
        before = vertices.copy()
        labels = parts.classify_parts(vertices,faces,[])
        self.assertEqual(labels.tolist(),
                         ['footwear','lower_body','hands','chest_detail','skirt_detail','skirt_detail'])
        labels[:] = 'other'
        labels[4] = 'skirt'
        locked = np.zeros(len(labels),bool)
        old_labels = labels.copy()
        details = parts.detail_regions(vertices,faces,[[4,5]],labels,locked)
        self.assertNotIn('skirt_detail',details)
        np.testing.assert_array_equal(labels,old_labels)
        np.testing.assert_array_equal(vertices,before)
        self.assertIs(panels.regions,parts.regions)

    def test_rejected_pair_releases_neighbor(self):
        links = [(0, 1, 3), (1, 2, 2), (2, 3, 1)]
        labels = np.arange(4)
        self.assertEqual(list(panels.matching(labels, links, set())), [(0, 1), (2, 3)])
        self.assertEqual(list(panels.matching(labels, links, {(0, 1)})), [(1, 2)])

    def test_guard(self):
        triangles = np.array([[[0., 0], [1, 0], [0, 1]], [[1., 0], [1, 1], [0, 1]]])
        area = np.ones(2)
        self.assertTrue(panels.acceptable(area, triangles, 2))
        self.assertFalse(panels.acceptable(area, triangles[::-1, ::-1], 2))
        self.assertFalse(panels.acceptable(area, triangles[[0, 0]], 2))
        self.assertFalse(panels.acceptable(np.array([1., 100.]), triangles, 2))
        self.assertFalse(panels.acceptable(area, triangles * 0, 2))

    def test_internal_split(self):
        mesh = np.array([[0, 1, 2], [1, 3, 2]])
        triangles = np.array([[[0., 0], [1, 0], [0, 1]], [[1., 0], [1, 1], [0, 1]]])
        self.assertTrue(panels.continuous(mesh, triangles))
        triangles[1] += 2
        self.assertFalse(panels.continuous(mesh, triangles))


if __name__ == '__main__':
    unittest.main()
