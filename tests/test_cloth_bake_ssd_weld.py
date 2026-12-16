"""Pin the Blender entry point's weld math without starting a cloth simulation."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

import numpy as np


def _run_weld(vertices, faces):
    # Importing the CLI would load a blend and run physics; execute only its weld function.
    src = Path(__file__).resolve().parents[1] / "cloth_bake_ssd.py"
    tree = ast.parse(src.read_text(encoding="utf-8"), filename=str(src))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "weld")

    class Mesh:
        def from_pydata(self, points, edges, polygons):
            self.points = points
            self.faces = polygons

        def update(self):
            pass

    link = []
    bpy = NS(data=NS(meshes=NS(new=lambda name: Mesh()),
                     objects=NS(new=lambda name, mesh: NS(name=name, data=mesh))))
    scope = {"np": np, "bpy": bpy, "sc": NS(collection=NS(objects=NS(link=link.append)))}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(src), "exec"), scope)
    src_obj = NS(name="test", matrix_world=np.eye(4), data=NS(
        vertices=[NS(co=v) for v in vertices], polygons=[NS(vertices=f) for f in faces]))
    obj, centers, members = scope["weld"](src_obj)
    return obj, centers, members, link


class TestSSDGridWeld(unittest.TestCase):
    def test_seam_group_uses_average_and_keeps_corner_correspondence(self):
        points = [(0.1, 0., 0.), (0.10001, 0., 0.), (0.2, 0., 0.), (0.3, 1., 0.)]
        obj, centers, members, link = _run_weld(points, [(0, 1, 2), (1, 2, 3)])
        self.assertEqual(members, {0: [0, 1], 1: [2], 2: [3]})
        self.assertEqual(obj.data.faces, [[0, 1, 2]])
        self.assertEqual(link, [obj])
        self.assertAlmostEqual(centers[0, 0], 0.100005, places=12)
        np.testing.assert_equal(np.array(obj.data.points), centers)

    def test_singletons_stay_at_original_positions(self):
        points = [(-3., 1., 0.), (0.2, 0., 0.), (0.3, 1., 0.)]
        _, centers, members, _ = _run_weld(points, [(0, 1, 2)])
        np.testing.assert_equal(centers, points)
        self.assertEqual(members, {0: [0], 1: [1], 2: [2]})


if __name__ == "__main__":
    unittest.main()
