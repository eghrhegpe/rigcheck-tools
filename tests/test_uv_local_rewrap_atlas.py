"""Whole-atlas promotion contract for a locally valid UV rewrap."""
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.uv import uv_local_rewrap as rewrap  # noqa: E402


class TestWholeAtlasRewrap(unittest.TestCase):
    def setUp(self):
        self.F = np.arange(9).reshape(3, 3)
        self.FT = self.F.copy()
        self.V = np.array([
            [0, 0, 0], [1, 0, 0], [0, 1, 0],
            [2, 0, 0], [3, 0, 0], [2, 1, 0],
            [4, 0, 0], [5, 0, 0], [4, 1, 0],
        ], dtype=float)
        self.VT = self.triangles(
            (0.125, 0.125), (0.3125, 0.125), (0.5625, 0.5625)
        ).reshape(-1, 2)
        self.before = self.VT[self.FT]
        self.inputs = tuple(x.copy() for x in (self.V, self.VT, self.F, self.FT))

    @staticmethod
    def triangles(*origins):
        shape = np.array([[0.0, 0.0], [0.125, 0.0], [0.0, 0.125]])
        return np.array(origins)[:, None, :] + shape

    def parameterizer(self, local):
        def parametrize(vertices, indices):
            np.testing.assert_array_equal(vertices, self.V[:6])
            np.testing.assert_array_equal(indices, self.F[:2])
            return np.arange(6), indices.copy(), local.reshape(-1, 2).copy()

        return patch.dict(sys.modules, {"xatlas": types.SimpleNamespace(parametrize=parametrize)})

    def checked(self, defects=(0, 1)):
        return rewrap.rewrap_local_checked(
            self.V, self.VT, self.F, self.FT, list(defects), density_match=False,
        )

    def assert_inputs_unchanged(self):
        for actual, original in zip((self.V, self.VT, self.F, self.FT), self.inputs):
            np.testing.assert_array_equal(actual, original)

    def test_locally_valid_rewrap_that_overlaps_an_untouched_island_rolls_back(self):
        # The first relocated triangle overlaps the untouched third triangle
        # in positive area, not merely along an edge or at a coincident point.
        local = self.triangles((0.59375, 0.59375), (0.3125, 0.5))
        with self.parameterizer(local):
            raw = rewrap.rewrap_local(self.V, self.F, self.before, [0, 1], density_match=False)
            result = self.checked()

        self.assertEqual(raw["decisions"]["rewrapped_faces"], [0, 1])
        np.testing.assert_array_equal(raw["UV"][:2], local)
        np.testing.assert_array_equal(raw["UV"][2], self.before[2])
        self.assertTrue(result["decisions"]["rejected"])
        self.assertEqual(result["decisions"]["reject_reason"], "whole_atlas_illegal")
        self.assertEqual(result["decisions"]["rewrapped_faces"], [])
        audit = result["decisions"]["whole_atlas_audit"]
        self.assertFalse(audit["audit_legal"])
        self.assertEqual(audit["cross_chart_pairs"], 1)
        np.testing.assert_array_equal(result["UV"], self.before)
        self.assert_inputs_unchanged()

    def test_globally_valid_rewrap_preserves_untouched_corners_exactly(self):
        local = self.triangles((0.125, 0.5), (0.3125, 0.5))
        with self.parameterizer(local):
            result = self.checked()

        self.assertFalse(result["decisions"]["rejected"])
        self.assertEqual(result["decisions"]["rewrapped_faces"], [0, 1])
        audit = result["decisions"]["whole_atlas_audit"]
        self.assertTrue(audit["audit_legal"])
        self.assertEqual(audit["cross_chart_pairs"], 0)
        np.testing.assert_array_equal(result["UV"][:2], local)
        self.assertEqual(result["UV"][2].tobytes(), self.before[2].tobytes())
        self.assert_inputs_unchanged()


    def test_finite_coordinates_that_overflow_audit_are_unverified(self):
        self.VT[6:] = [(-1e308, -1e308), (1e308, 1e308), (1e308, -1e308)]
        before = self.VT[self.FT]
        local = self.triangles((0.125, 0.5), (0.3125, 0.5))
        with self.parameterizer(local), np.errstate(over="ignore", invalid="ignore"):
            result = self.checked()
        self.assertTrue(result["decisions"]["rejected"])
        self.assertEqual(result["decisions"]["reject_reason"], "whole_atlas_unverified")
        self.assertEqual(result["decisions"]["rewrapped_faces"], [])
        np.testing.assert_array_equal(result["UV"], before)

    def test_no_local_candidate_skips_whole_atlas_audit(self):
        with patch("core.uv_legalize.whole_atlas_audit") as audit:
            result = self.checked(())

        audit.assert_not_called()
        self.assertFalse(result["decisions"]["rejected"])
        self.assertEqual(result["decisions"]["rewrapped_faces"], [])
        np.testing.assert_array_equal(result["UV"], self.before)
        self.assert_inputs_unchanged()

    def test_invalid_indices_are_rejected_before_atlas_access(self):
        negative_ft = self.FT.copy()
        negative_ft[0, 0] = -1
        fractional_ft = self.FT.astype(float)
        fractional_ft[0, 0] = 0.5
        out_of_range_f = self.F.copy()
        out_of_range_f[0, 0] = len(self.V)
        cases = (
            ("negative FT", self.F, negative_ft, [0]),
            ("fractional FT", self.F, fractional_ft, [0]),
            ("out-of-range F", out_of_range_f, self.FT, [0]),
            ("negative defect face", self.F, self.FT, [-1]),
        )
        for label, f, ft, defects in cases:
            with self.subTest(label=label), self.assertRaises(ValueError):
                rewrap.rewrap_local_checked(
                    self.V, self.VT, f, ft, defects, density_match=False,
                )
        self.assert_inputs_unchanged()


if __name__ == "__main__":
    unittest.main()
