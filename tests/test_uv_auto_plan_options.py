"""Option contract and pure-helper regressions for uv_auto_plan refactor."""
import unittest

import numpy as np

from tools.uv import uv_auto_plan as ap


def _points():
    pts = np.array([[x, y, 0.0] for x in range(5) for y in range(5)], float)
    pts[:, 1] += np.linspace(0, 1, len(pts))
    return pts


class TestUvAutoPlanOptions(unittest.TestCase):
    def test_manifold_core_keeps_input_when_no_bad_edge(self):
        mesh = np.array([[0, 1, 2], [1, 3, 2]], int)
        ids = np.array([0, 1])
        kept, dropped = ap.manifold_core(mesh, ids)
        assert dropped == 0 and kept is ids


    def test_manifold_core_trims_faces_touching_nonmanifold_edge(self):
        faces = [[0, 1, 2], [0, 1, 3], [0, 1, 4]]
        faces += [[10 + 3 * i, 11 + 3 * i, 12 + 3 * i] for i in range(77)]
        mesh = np.array(faces, int)
        ids = np.arange(len(faces))
        kept, dropped = ap.manifold_core(mesh, ids)
        assert dropped == 3
        assert kept.tolist() == list(range(3, 80))


    def test_choices_are_deterministic_for_role_and_explore(self):
        pts = _points()
        normal = list(ap.choices(pts, "tail", False))
        assert normal[0] == {"root_fraction": 0.12, "strength": 16, "bias": 2.0, "crease": 1.5}
        assert list(ap.choices(pts, "cap", False)) == normal + [
            {"root_fraction": 0.04,
             "root_vertices": [24, 19, 23, 18, 14, 22, 13, 17, 9],
             "strength": 28, "bias": 2.0, "crease": 1.5}]
        assert all(0.025 <= p["root_fraction"] <= 0.15
                   for p in ap.choices(pts, "tail", True))


    def test_select_rejects_nonfinite_metrics(self):
        rows = [
            {"name": "a", "geometry": "OK", "semantic": "PASS",
             "metrics": dict(zip(ap.OBJECTIVES, [1, 2, 3, 4, 5]))},
            {"name": "b", "geometry": "SEAM_CLEAN", "semantic": "PASS",
             "metrics": dict(zip(ap.OBJECTIVES, [2, 2, 3, 4, 5]))},
        ]
        assert ap.select(rows) == (["a"], "a")
        rows[0]["metrics"]["dist_p95"] = float("nan")
        with self.assertRaisesRegex(ValueError, "nonfinite"):
            ap.select(rows)


    def test_option_parser_accepts_keywords_and_rejects_positional(self):
        cfg = ap._resolve_options(("blender", "explore"), {"blender": "blender.exe", "explore": True},
                                  {"blender": "default", "explore": False})
        assert cfg == {"blender": "blender.exe", "explore": True}
        with self.assertRaisesRegex(TypeError, "unknown option"):
            ap._resolve_options(("blender", "explore"), {"typo": True}, {})
        with self.assertRaises(TypeError):
            ap.plan_part("tail", [0], None, None, None, "blender.exe")
        with self.assertRaises(TypeError):
            ap.assemble(None, None, {}, {}, None, "base.obj")
        with self.assertRaisesRegex(TypeError, "unknown option"):
            ap.plan_part("tail", [0], None, None, None, typo=True)
        with self.assertRaisesRegex(TypeError, "unknown option"):
            ap.assemble(None, None, {}, {}, None, typo=True)
        with self.assertRaisesRegex(TypeError, "required"):
            ap.assemble(None, None, {}, {}, None)
