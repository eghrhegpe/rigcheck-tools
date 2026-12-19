"""xatlas_pack 的最小回归：显式 PackOptions 不被静默丢弃。"""
import unittest

import numpy as np

from tools.uv.xatlas_pack import atlas_generate


def _tetra():
    v = np.array([
        [0.0, 0.0, 0.0], [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
    ], dtype=np.float32)
    f = np.array([
        [0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2],
    ], dtype=np.uint32)
    return v, f


def _pack(v, f, **options):
    # Four-face integration fixture: exercise the native option wiring without
    # brute-forcing a production-sized atlas. Production defaults are unchanged.
    return atlas_generate(v, f, resolution=64, **options)


class XatlasPackTest(unittest.TestCase):
    def test_atlas_generate_returns_triangles(self):
        v, f = _tetra()
        vm, idx, uv, used = _pack(v, f)
        self.assertEqual(np.asarray(idx).size % 3, 0)
        self.assertGreaterEqual(len(uv), 4)
        self.assertIs(used["bruteForce"], True)
        self.assertIs(used["rotate_charts_to_axis"], True)

    def test_brute_threshold_and_override(self):
        v, f = _tetra()
        _, _, _, used = _pack(v, f, max_brute_tris=1)
        self.assertIs(used["bruteForce"], False)
        _, _, _, used = _pack(v, f, brute_force=True, max_brute_tris=1)
        self.assertIs(used["bruteForce"], True)

    def test_no_axis_rotate_is_explicit(self):
        v, f = _tetra()
        _, _, _, used = _pack(v, f, rotate_charts_to_axis=False)
        self.assertIs(used["rotate_charts_to_axis"], False)

    def test_chart_option_passthrough(self):
        v, f = _tetra()
        _, _, _, used = _pack(v, f, chart_options={"normal_seam_weight": 50.0})
        self.assertEqual(used["chart.normal_seam_weight"], 50.0)

    def test_unknown_pack_option_raises(self):
        v, f = _tetra()
        with self.assertRaises(AttributeError):
            _pack(v, f, not_a_real_option=True)


if __name__ == "__main__":
    unittest.main()
