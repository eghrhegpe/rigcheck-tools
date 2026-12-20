"""Hair UV orientation controls."""
from pathlib import Path
import sys
import unittest
import tempfile
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_semantic_hair as hair


class HairTests(unittest.TestCase):
    def setUp(self):
        self.points = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
        self.mesh = np.array([[0, 1, 2], [1, 3, 2]])
        self.ids = np.arange(2)
        self.uv = self.points[self.mesh, :2]

    def test_axis_and_shape(self):
        for scale in (1., 1000.):
            vertices = self.points * scale
            growth = hair.field(vertices, self.mesh, self.ids)
            for angle in (0., np.pi / 2, np.pi):
                rotation = np.array([[np.cos(angle), np.sin(angle)], [-np.sin(angle), np.cos(angle)]])
                source = self.uv @ rotation
                result, _ = hair.orient(vertices, self.mesh, self.ids, source, growth)
                _, report = hair.orient(vertices, self.mesh, self.ids, result, growth, False)
                self.assertLess(report['error_deg'], 1e-6)
                np.testing.assert_allclose(result - result.mean((0, 1)), self.uv - .5, atol=1e-10)

    def test_mixed_island_untouched(self):
        subset = np.array([0])
        growth = hair.field(self.points, self.mesh, subset)
        result, report = hair.orient(self.points, self.mesh, subset, -self.uv, growth)
        self.assertEqual(report['rotated'], 0)
        np.testing.assert_array_equal(result, -self.uv)

    def test_merge_preserves_area_and_rejects_flipped_candidate(self):
        growth = hair.field(self.points, self.mesh, self.ids)
        split = self.uv.copy()
        split[1] += [2, 0]
        with tempfile.TemporaryDirectory() as directory:
            for sign in (1, -1):
                def unwrap(script, args, blender):
                    np.save(args[1], self.uv * [sign, 1])

                with patch.object(hair.uv_regen, 'blender_script', unwrap):
                    output, changes = hair.merge_round(self.points, self.mesh, self.ids, split,
                                                       growth, None, directory, 0)
                if sign == 1:
                    self.assertEqual(len(changes), 1)
                    np.testing.assert_allclose(output - output.min((0, 1)), self.uv)
                else:
                    self.assertFalse(changes)
                    np.testing.assert_array_equal(output, split)

    def test_merge_round_options_and_call_modes(self):
        growth = hair.field(self.points, self.mesh, self.ids)
        split = self.uv.copy()
        split[1] += [2, 0]
        with tempfile.TemporaryDirectory() as directory:
            def unwrap(script, args, blender):
                np.save(args[1], self.uv)

            opts = dict(growth=growth, blender=None, directory=directory, step=3)
            cfg = hair.normalize_merge_round_params(opts)
            self.assertEqual(cfg["step"], 3)
            self.assertIs(cfg["growth"], growth)
            with patch.object(hair.uv_regen, 'blender_script', unwrap):
                legacy = hair.merge_round(self.points, self.mesh, self.ids, split,
                                          growth, None, directory, 3)
                keyword = hair.merge_round(self.points, self.mesh, self.ids, split, **opts)
                params = hair.merge_round(self.points, self.mesh, self.ids, split,
                                          params=opts)
            for got in (keyword, params):
                np.testing.assert_array_equal(got[0], legacy[0])
                self.assertEqual(got[1], legacy[1])
            bad_calls = (
                (lambda: hair.normalize_merge_round_params({"nope": 1}), ValueError),
                (lambda: hair.merge_round(self.points, self.mesh, self.ids, split,
                                          growth, growth=growth, directory=directory, step=3),
                 TypeError),
                (lambda: hair.merge_round(self.points, self.mesh, self.ids, split,
                                          growth, None, directory, nope=1), TypeError),
            )
            for call, error in bad_calls:
                with self.assertRaises(error):
                    call()


    def test_orient_options_and_call_modes(self):
        growth = hair.field(self.points, self.mesh, self.ids)
        self.assertEqual(hair.normalize_orient_params(), {"rotate": True})
        kw = hair.orient(self.points, self.mesh, self.ids, -self.uv, growth)
        pos = hair.orient(self.points, self.mesh, self.ids, -self.uv, growth, True)
        par = hair.orient(self.points, self.mesh, self.ids, -self.uv, growth,
                          params={"rotate": True})
        for got in (pos, par):
            np.testing.assert_array_equal(got[0], kw[0])
            self.assertEqual(got[1], kw[1])
        off = hair.orient(self.points, self.mesh, self.ids, -self.uv, growth, rotate=False)
        off_par = hair.orient(self.points, self.mesh, self.ids, -self.uv, growth,
                              params={"rotate": False})
        np.testing.assert_array_equal(off[0], -self.uv)
        np.testing.assert_array_equal(off_par[0], off[0])
        self.assertEqual(off_par[1], off[1])
        bad_calls = (
            (lambda: hair.normalize_orient_params({"nope": 1}), ValueError),
            (lambda: hair.normalize_orient_params(nope=1), TypeError),
            (lambda: hair.orient(self.points, self.mesh, self.ids, -self.uv, growth,
                                 False, params={"rotate": False}), TypeError),
            (lambda: hair.orient(self.points, self.mesh, self.ids, -self.uv, growth,
                                 False, rotate=True), TypeError),
            (lambda: hair.orient(self.points, self.mesh, self.ids, -self.uv, growth, False, 1),
             TypeError),
            (lambda: hair.orient(self.points, self.mesh, self.ids, -self.uv, growth, nope=1),
             TypeError),
        )
        for call, error in bad_calls:
            with self.assertRaises(error):
                call()

    def test_selection_requires_unambiguous_strand(self):
        with self.assertRaises(ValueError):
            hair.strand(self.points, self.mesh)
        np.testing.assert_array_equal(hair.strand(self.points, self.mesh, 1), self.ids)
        with self.assertRaises(ValueError):
            hair.field(self.points, self.mesh, self.ids, 0)


if __name__ == '__main__':
    unittest.main()
