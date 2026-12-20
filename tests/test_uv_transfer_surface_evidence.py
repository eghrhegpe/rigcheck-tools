"""Geometric evidence used by the single-source-triangle UV transfer."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from tools.uv import uv_transfer_surface as ts


class SurfaceTransferEvidence(unittest.TestCase):
    def test_long_surface_is_not_dropped_by_centroid_candidate_limit(self):
        # The long face contains the entire destination but has a distant centroid.
        # All 12 small faces have closer centroids but are vertically 1+ units away.
        long = [[0, 0, 0], [100, 0, 0], [0, 1, 0]]
        distractors = [
            [[0, 0, z], [1, 0, z], [0, 1, z]]
            for z in np.linspace(1.0, 2.0, 12)
        ]
        source = np.asarray([long, *distractors], dtype=float).reshape(-1, 3)
        source_faces = np.arange(len(source)).reshape(-1, 3)
        source_uv = source[source_faces, :2] / 100
        destination = np.asarray([[0.1, 0.1, 0], [0.3, 0.1, 0], [0.1, 0.3, 0]])
        destination_faces = np.array([[0, 1, 2]])

        result = ts.transfer_surface(source, source_faces, source_uv,
                                     destination, destination_faces, max_dist=0.1,
                                     normal_filter=False)

        np.testing.assert_array_equal(result["tri_id"], [0, 0, 0])
        np.testing.assert_array_equal(result["uncovered"], [[False, False, False]])
        np.testing.assert_allclose(result["low_uvc"], destination[None, :, :2] / 100,
                                   rtol=0, atol=1e-10)

    def test_acceptable_face_centroid_does_not_cover_distant_corner(self):
        source = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
        faces = np.array([[0, 1, 2]])
        source_uv = source[faces, :2]
        destination = np.array([[0.1, 0.1, 0], [0.3, 0.1, 0], [0.1, 0.3, 0.24]])
        result = ts.transfer_surface(source, faces, source_uv, destination, faces,
                                     max_dist=0.1, normal_filter=False)

        np.testing.assert_allclose(result["dist"], [0, 0, 0.24], rtol=0, atol=1e-10)
        np.testing.assert_array_equal(result["uncovered"], [[False, False, True]])
        for key in ("low_uvc", "high_uvc"):
            np.testing.assert_allclose(result[key][0, :2], destination[:2, :2],
                                       rtol=0, atol=1e-10)
            self.assertTrue(np.isnan(result[key][0, 2]).all(), result[key])
        self.assertFalse(result["cross_chart_faces"][0])


    def test_planar_corner_on_another_triangle_in_same_chart_is_covered(self):
        source = np.asarray([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
        source_faces = np.asarray([[0, 1, 2], [0, 2, 3]])
        destination = np.asarray([[0.5, 0.1, 0], [0.8, 0.1, 0], [0.2, 0.8, 0]])
        result = ts.transfer_surface(source, source_faces, source[source_faces, :2],
                                     destination, np.asarray([[0, 1, 2]]),
                                     max_dist=0.01, normal_filter=False)

        np.testing.assert_array_equal(result["tri_id"], [0, 0, 1])
        np.testing.assert_array_equal(result["uncovered"], [[False, False, False]])
        np.testing.assert_allclose(result["low_uvc"], destination[None, :, :2],
                                   rtol=0, atol=1e-10)
        self.assertFalse(result["cross_chart_faces"][0])

    def test_non_coplanar_same_chart_keeps_seed_triangle_mapping(self):
        # 同一 chart 的弯折两三角：角点即使更贴近另一三角，也保持按面种子三角
        # 统一重心投影；若逐角点切到最近三角，真实服装会出现大量面内折返。
        source = np.asarray([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
        source_faces = np.asarray([[0, 1, 2], [0, 2, 3]])
        source_uv = np.asarray([[[0., 0.], [1., 0.], [0., 1.]],
                                [[0., 0.], [0., 1.], [-1., 0.]]], float)
        destination = np.asarray([[0.2, 0.2, 0], [0.5, 0.1, 0], [0, 0.5, 0.5]], float)
        result = ts.transfer_surface(source, source_faces, source_uv,
                                     destination, np.asarray([[0, 1, 2]]),
                                     max_dist=1.0, normal_filter=False)
        self.assertEqual(int(result["face_chart"][0]), 0)
        np.testing.assert_array_equal(result["uncovered"], [[False, False, False]])
        # 第三角在 seed 三角(0,1,2)上的垂足为 (0,0.5,0)，UV 应为 [0,0.5]，
        # 而不是切到弯折三角(0,2,3)后的 [-0.5,0.5]。
        np.testing.assert_allclose(result["low_uvc"][0, 2], [0.0, 0.5],
                                   rtol=0, atol=1e-10)

    def test_cross_chart_corner_on_adjacent_source_triangle_is_covered(self):
        # 低模面跨源缝：面心在左 chart（seed=0），右侧角点落在右 chart 的源表面上（到表面距离 0），
        # 但它到 seed 三角的距离 > max_dist。角点是否覆盖应看「到高模表面的距离」，不是到 seed 三角的距离。
        Vh = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]], float)
        Fh = np.array([[0, 1, 2], [0, 2, 3], [1, 4, 5], [1, 5, 2]], int)
        UVh = np.array([
            [[0.05, 0.05], [0.45, 0.05], [0.45, 0.45]],
            [[0.05, 0.05], [0.45, 0.45], [0.05, 0.45]],
            [[0.55, 0.05], [0.95, 0.05], [0.95, 0.45]],
            [[0.55, 0.05], [0.95, 0.45], [0.55, 0.45]]], float)
        Vl = np.array([[0, 0, 0], [1.2, 0, 0], [1.2, 1, 0]], float)
        Fl = np.array([[0, 1, 2]], int)
        r = ts.transfer_surface(Vh, Fh, UVh, Vl, Fl, max_dist=0.01,
                                normal_filter=True, candidate_k=24)
        np.testing.assert_array_equal(r["face_chart"], [0])
        np.testing.assert_array_equal(r["uncovered"], [[False, False, False]])
        self.assertTrue(r["cross_chart_faces"][0])
        self.assertTrue(np.isfinite(r["low_uvc"]).all(), r["low_uvc"])
        np.testing.assert_allclose(r["low_uvc"][0, 0], [0.05, 0.05], atol=1e-10)
        print("OK cross_chart_corner_covered")

    def test_island_precision_is_graded_and_validated(self):
        V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                      [2, 0, 0], [3, 0, 0], [2, 1, 0]], float)
        F = np.array([[0, 1, 2], [3, 4, 5]], int)
        UV = np.array([[[0.0, 0.0], [0.3, 0.0], [0.0, 0.3]],
                       [[0.7, 0.7], [1.0, 0.7], [0.7, 1.0]]], float)
        Vl = np.array([[0.5, 0.2, 0], [2.5, 0.2, 0], [1.0, 0.8, 0]], float)
        Fl = np.array([[0, 1, 2]], int)
        base = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0)
        self.assertEqual(base["island_precision"], 0.0)
        self.assertEqual(base["island_action"], "preserve")
        self.assertFalse(base["uncovered"].any())
        self.assertTrue(base["island_conflict"].any())
        self.assertFalse(base["island_conflict_qualified"].any())
        self.assertAlmostEqual(float(base["island_support"][0]), 2.0 / 3.0, places=12)
        mid = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_precision=0.5)
        loose = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_precision=0.2)
        strict = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_precision=1.0)
        self.assertTrue(mid["uncovered"].any())
        self.assertFalse(loose["uncovered"].any())
        self.assertTrue(strict["uncovered"].any())
        preserved = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0,
                                        island_precision=1.0, island_action="preserve")
        self.assertEqual(preserved["island_action"], "preserve")
        self.assertTrue(preserved["island_conflict_qualified"].any())
        self.assertFalse(preserved["uncovered"].any())
        self.assertTrue(np.isfinite(preserved["low_uvc"]).all())
        explicitly_dropped = ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0,
                                                 island_action="drop")
        self.assertEqual(explicitly_dropped["island_precision"], 1.0)
        self.assertTrue(explicitly_dropped["uncovered"].any())
        with self.assertRaises(ValueError):
            ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_precision=1.01)
        with self.assertRaises(ValueError):
            ts.transfer_surface(V, F, UV, Vl, Fl, max_dist=1.0, island_action="bogus")

    def test_experiment_never_overwrites_output_with_fabricated_uv(self):
        V = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
        F = np.array([[0, 1, 2]])
        with TemporaryDirectory() as td:
            out = Path(td) / "reference.obj"
            out.write_text("original", encoding="utf-8")
            UV = np.array([[[np.nan, np.nan], [0.25, 0.25], [0.5, 0.5]]])
            with self.assertRaisesRegex(ValueError, "unverified UV"):
                ts.write_transfer_obj(out, V, F, UV)
            self.assertEqual(out.read_text(encoding="utf-8"), "original")

    def test_closest_edge_in_scalene_triangle_is_orthogonal_projection(self):
        source = np.asarray([[0, 0, 0], [4, 0, 0], [0, 2, 0]], dtype=float)
        faces = np.asarray([[0, 1, 2]])
        destination = np.asarray([[1, 0.1, 0], [1, 0.2, 0], [3, 1.5, 0]])
        result = ts.transfer_surface(source, faces, source[faces, :2], destination, faces,
                                     max_dist=1.0, normal_filter=False)

        # Hypotenuse x + 2y = 4: projection (2.6, 0.7), distance 2/sqrt(5).
        # Clipping and renormalizing barycentrics incorrectly yields (2, 1).
        np.testing.assert_allclose(result["dist"][2], 2 / np.sqrt(5), rtol=0, atol=1e-10)
        np.testing.assert_array_equal(result["uncovered"], [[False, False, False]])
        np.testing.assert_allclose(result["low_uvc"][0, 2], [2.6, 0.7],
                                   rtol=0, atol=1e-10)


if __name__ == "__main__":
    unittest.main()
