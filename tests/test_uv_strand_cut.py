"""Controls for geometry-only longitudinal seams and direction-aware island grouping."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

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


    def test_strand_cut_param_modes_and_bind_legacy(self):
        vertices = np.array([[.1 * np.cos(angle), height, .1 * np.sin(angle)]
                             for height in range(4) for angle in np.arange(8) * np.pi / 4])
        faces = []
        for index in range(24):
            neighbor = index // 8 * 8 + (index + 1) % 8
            faces.extend([[index, neighbor, index + 8], [neighbor, neighbor + 8, index + 8]])
        faces = np.array(faces)
        distance = 3 - vertices[:, 1]
        growth = {index: np.array([0., -1., 0.]) for index in range(len(faces))}
        self.assertEqual(strand.normalize_longitudinal_params(),
                         {"bias": 1., "crease": .0, "axis": 1, "root_vertex": None})
        kw = dict(bias=2., crease=.5, axis=1, root_vertex=0)
        a = strand.longitudinal(vertices, faces, distance, growth, **kw)
        b = strand.longitudinal(vertices, faces, distance, growth, params=kw)
        c = strand.longitudinal(vertices, faces, distance, growth, *kw.values())
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        d = strand.normalize_generate_params({"strength": 16., "directory": Path("/tmp/x")})
        self.assertEqual(d["refine"], False)
        self.assertEqual(d["axis"], 1)
        self.assertEqual(d["root_vertices"], None)
        self.assertEqual(d["root_vertex"], None)
        self.assertEqual(d["root_fraction"], .12)

        def plain(x):
            if isinstance(x, np.ndarray):
                return ('nd', str(x.dtype), x.shape, x.tolist())
            if isinstance(x, np.generic):
                return plain(x.item())
            if isinstance(x, dict):
                return {k: plain(v) for k, v in x.items()}
            if isinstance(x, (list, tuple)):
                return tuple(plain(v) for v in x)
            return x

        def fake_unfold(points, faces_, cuts, blender, path):
            return np.stack([points[faces_][:, :, 0], points[faces_][:, :, 2]], axis=-1)

        def fake_cluster(points, faces_, tris, growth_, strength, span=None):
            return np.zeros(len(faces_), dtype=int), float(strength)

        def fake_align(points, faces_, tris, labels, growth_):
            return tris.copy(), growth_

        with patch.object(strand, "unfold", fake_unfold), \
                patch.object(strand, "cluster", fake_cluster), \
                patch.object(strand, "align", fake_align):
            gkw = dict(strength=8., directory=Path("/tmp/sc_test"), refine=True,
                       axis="y", root_vertices=[0, 1, 2], root_vertex=2, root_fraction=.2)
            ga = strand.generate(vertices, faces, "blender", 1.2, .3, **gkw)
            gb = strand.generate(vertices, faces, "blender", 1.2, .3, params=gkw)
            gc = strand.generate(vertices, faces, "blender", 1.2, .3, *gkw.values())
            self.assertEqual(plain(ga), plain(gb))
            self.assertEqual(plain(ga), plain(gc))
        with self.assertRaises(TypeError):
            strand.generate(vertices, faces, "blender", 1., 0.)
        with self.assertRaises(TypeError):
            strand.generate(vertices, faces, "blender", 1., 0., strength=16.)
        for fn in (strand.normalize_longitudinal_params, strand.normalize_generate_params):
            with self.assertRaises(ValueError):
                fn({"not_a_param": 1})
            with self.assertRaises(TypeError):
                fn(not_a_param=1)
        for call in (lambda: strand.longitudinal(vertices, faces, distance, growth, 2., bias=2.),
                     lambda: strand.longitudinal(vertices, faces, distance, growth, 2., params={"bias": 2.}),
                     lambda: strand.generate(vertices, faces, "b", 1., 0., 16.),
                     lambda: strand.generate(vertices, faces, "b", 1., 0., params={"strength": 16.})):
            with self.assertRaises(TypeError):
                call()
        with self.assertRaises(TypeError):
            strand.longitudinal(vertices, faces, distance, growth, 1, 2, 3, 4, 5)
        with self.assertRaises(TypeError):
            strand.generate(vertices, faces, "b", 1., 0., 1, 2, 3, 4, 5, 6, 7, 8)


    def test_align_options_and_call_modes(self):
        points = np.zeros((4, 3))
        faces = np.array([[0, 1, 2], [1, 3, 2], [0, 2, 3]])
        triangles = np.array([[[0., 0.], [1., 0.], [0., 1.]],
                              [[1., 0.], [1.3, 1.], [.2, 1.1]],
                              [[2., 0.], [3., .2], [2.3, 1.2]]])
        labels = np.array([0, 0, 1])
        growth = np.ones(3)
        forward = np.array([True, False, True])
        self.assertEqual(strand.normalize_align_params(), {"forward": None})
        with patch.object(strand.hair, "angles",
                          lambda *a, **k: (np.array([0, 1, 2]),
                                           np.array([.3, .5, 2.0]),
                                           np.array([1., 2., 1.5]))):
            kw = strand.align(points, faces, triangles, labels, growth, forward=forward)
            pos = strand.align(points, faces, triangles, labels, growth, forward)
            par = strand.align(points, faces, triangles, labels, growth,
                               params={"forward": forward})
            for got in (pos, par):
                np.testing.assert_array_equal(got[0], kw[0])
                self.assertEqual(got[1], kw[1])
            off = strand.align(points, faces, triangles, labels, growth, params={"forward": None})
            pos_off = strand.align(points, faces, triangles, labels, growth, None)
            np.testing.assert_array_equal(off[0], pos_off[0])
            self.assertEqual(off[1], pos_off[1])
        with patch.object(strand.hair, "angles",
                          lambda *a, **k: (np.array([0, 1, 2]),
                                           np.array([0., np.pi, 2.0]),
                                           np.array([1., 2., 1.5]))):
            with self.assertRaises(ValueError):
                strand.align(points, faces, triangles, labels, growth,
                             forward=np.array([True, True, False]))
        bad_calls = (
            (lambda: strand.normalize_align_params({"nope": 1}), ValueError),
            (lambda: strand.normalize_align_params(nope=1), TypeError),
            (lambda: strand.align(points, faces, triangles, labels, growth,
                                  forward, params={"forward": forward}), TypeError),
            (lambda: strand.align(points, faces, triangles, labels, growth, None,
                                  forward=forward), TypeError),
            (lambda: strand.align(points, faces, triangles, labels, growth, None, 1), TypeError),
            (lambda: strand.align(points, faces, triangles, labels, growth, nope=1), TypeError),
        )
        for call, error in bad_calls:
            with self.assertRaises(error):
                call()


    def test_cluster_options_and_call_modes(self):
        points = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
        faces = np.array([[0, 1, 2], [1, 3, 2]])
        triangles = points[faces, :2]
        growth = {0: np.array([0., -1., 0.]), 1: np.array([0., -1., 0.])}
        flip = {0: np.array([0., -1., 0.]), 1: np.array([0., 1., 0.])}
        forward = np.array([True, True])
        self.assertEqual(strand.normalize_cluster_params(),
                         {"span": None, "forward": None})
        base = strand.cluster(points, faces, triangles, growth, 16)
        pos = strand.cluster(points, faces, triangles, growth, 16, 0.01, forward)
        par = strand.cluster(points, faces, triangles, growth, 16,
                             params={"span": 0.01, "forward": forward})
        both = strand.cluster(points, faces, triangles, growth, 16, span=0.01, forward=forward)
        for got in (pos, par, both):
            np.testing.assert_array_equal(got[0], pos[0])
            self.assertEqual(got[1], pos[1])
        np.testing.assert_array_equal(base[0], both[0])
        self.assertEqual(base[1], both[1])
        flipped = strand.cluster(points, faces, triangles, flip, 16)
        self.assertNotEqual(set(flipped[0]), set(base[0]))
        par_override = strand.cluster(points, faces, triangles, growth, 16,
                                      params={"span": 0.01}, span=None)
        np.testing.assert_array_equal(par_override[0], base[0])
        self.assertEqual(par_override[1], base[1])
        for bad_call, error in (
            (lambda: strand.normalize_cluster_params({"nope": 1}), ValueError),
            (lambda: strand.normalize_cluster_params(nope=1), TypeError),
            (lambda: strand.cluster(points, faces, triangles, growth, 16, 0.01,
                                    span=0.01), TypeError),
            (lambda: strand.cluster(points, faces, triangles, growth, 16, 0.01,
                                    params={"span": 0.01}), TypeError),
            (lambda: strand.cluster(points, faces, triangles, growth, 16,
                                    foo=1), TypeError),
            (lambda: strand.cluster(points, faces, triangles, growth, 16, 0.01,
                                    forward, 1), TypeError),
        ):
            with self.assertRaises(error):
                bad_call()


if __name__ == '__main__':
    unittest.main()
