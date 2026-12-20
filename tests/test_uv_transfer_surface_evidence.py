"""Geometric evidence used by the single-source-triangle UV transfer."""

import unittest
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from uv import uv_transfer_surface as ts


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

    def test_experiment_never_overwrites_output_with_fabricated_uv(self):
        root = Path(__file__).resolve().parents[1]
        writer = runpy.run_path(str(root / "reports/c_uv/scripts/run_experiment.py"))["write_uv_obj"]
        V = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
        F = np.array([[0, 1, 2]])
        with TemporaryDirectory() as td:
            out = Path(td) / "reference.obj"
            out.write_text("original", encoding="utf-8")
            UV = np.array([[[np.nan, np.nan], [0.25, 0.25], [0.5, 0.5]]])
            with self.assertRaisesRegex(ValueError, "unverified UV"):
                writer(str(out), V, F, UV)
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
