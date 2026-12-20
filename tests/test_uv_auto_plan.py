"""Controls for geometry-only discovery, fair candidate selection and fallback."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_auto_plan as planner


def row(name, values, geometry='OK', semantic='PASS'):
    return dict(name=name, geometry=geometry, semantic=semantic,
                metrics=dict(zip(planner.OBJECTIVES, values)))


def sheet(n=8):
    points = np.array([[i, j, 0.] for i in range(n) for j in range(n)], float)
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            a, b, c, d = i*n+j, (i+1)*n+j, (i+1)*n+j+1, i*n+j+1
            faces.extend([[a, b, c], [a, c, d]])
    return points, np.array(faces)


class PlanTests(unittest.TestCase):
    def test_gates_before_pareto(self):
        rows = [row('warn', [0] * 5, geometry='WARN'),
                row('bad', [0] * 5, semantic='FAIL'),
                row('clean', [1, 0, 1, 2, 1], geometry='SEAM_CLEAN'),
                row('dominated', [2, 0, 1, 2, 1]),
                row('alternative', [2, 0, 1, 1, 3])]
        frontier, winner = planner.select(rows)
        self.assertEqual(frontier, ['clean', 'alternative'])
        self.assertEqual(winner, 'clean')

    def test_no_eligible_candidate(self):
        self.assertEqual(planner.select([dict(error='failed'), row('x', [1] * 5, semantic='WARN')]),
                         ([], None))

    def test_uneven_scale_and_alternate_settings(self):
        points = np.array([[index % 5, index, index % 7] for index in range(64)], float)
        for role in ('tail', 'cap', 'fringe'):
            first = list(planner.choices(points, role))
            alternate = list(planner.choices(points, role, True))
            self.assertFalse(any(item in first for item in alternate))
            self.assertEqual(first, list(planner.choices(points * 2 + 3, role)))

    def test_detect_by_geometry_not_face_order(self):
        for start, stop, width, role in [(.4, .96, .2, 'tail'), (.82, .99, .14, 'cap'),
                                         (.82, .99, .16, None),
                                         (.1, .3, .18, None)]:
            vertices = np.array([[width * np.cos(angle), height, width * np.sin(angle)]
                                 for height in [start, stop] for angle in np.arange(16) * np.pi / 8])
            vertices = np.vstack([vertices, [0, 0, 0], [0, 1, 0]])
            faces = []
            for index in range(16):
                other = (index + 1) % 16
                faces.extend([[index, other, index + 16], [other, other + 16, index + 16]])
            found = planner.discover(vertices, np.array(faces[::-1]))
            self.assertEqual(set(found), {role} if role else set())

    def test_manifold_core_leaves_a_clean_sheet_alone(self):
        _, faces = sheet()
        ids = np.arange(len(faces))
        kept, dropped = planner.manifold_core(faces, ids)
        np.testing.assert_array_equal(kept, ids)
        self.assertEqual(dropped, 0)

    def test_manifold_core_keeps_the_input_index_space(self):
        _, faces = sheet()
        ids = np.arange(20, 40)
        kept, dropped = planner.manifold_core(faces, ids)
        self.assertEqual(dropped, 0)
        np.testing.assert_array_equal(kept, ids)

    def test_manifold_core_drops_only_the_fused_neighbourhood(self):
        points, faces = sheet()
        side = int(round(len(points) ** .5))
        left, right = 3*side + 4, 4*side + 5    # the shared diagonal of one quad
        self.assertEqual(sum(1 for line in faces if left in line and right in line), 2)
        fused = np.vstack((faces, [[left, right, 0]]))
        kept, dropped = planner.manifold_core(fused, np.arange(len(fused)))
        self.assertEqual(dropped, int(np.isin(fused, [left, right]).any(axis=1).sum()))
        self.assertLess(dropped, .15 * len(fused))
        self.assertFalse(np.isin(kept, np.flatnonzero(np.isin(fused, [left, right]).any(axis=1))).any())
        self.assertFalse([pair for pair in planner.cut.metrics.build_edges(fused[kept])[1] if len(pair) > 2])

    def test_manifold_core_refuses_when_the_region_is_mostly_fused(self):
        fused = np.array([[0, 1, 2], [0, 2, 3], [0, 2, 4], [0, 5, 1]])
        kept, dropped = planner.manifold_core(fused, np.arange(4), floor=.5)
        self.assertEqual((len(kept), dropped), (4, 0))
        np.testing.assert_array_equal(kept, np.arange(4))

    def assemble_case(self, offset):
        vertices = np.array([[0., 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
        mesh = np.array([[0, 1, 2], [0, 2, 3]])
        lookup = np.array([0, 1, 2, 0, 2, 3])
        uv = np.array([[0., 0], [1, 0], [1, 1], [0, 1]])
        with patch.object(planner.cut.metrics, 'load_obj', return_value=(vertices, mesh, lookup, uv)), \
                patch.object(planner.cut.panels, 'evaluate', return_value={'charts': 2}):
            return planner.assemble(vertices + offset, mesh, {}, dict(parts={}), Path('.'),
                                    base=Path('base.obj'), blender=None)

    def test_assemble_survives_the_obj_decimal_round_trip(self):
        self.assertEqual(self.assemble_case(4e-7)['selected'], 'base')
        self.assertEqual(self.assemble_case(-4e-7)['selected'], 'base')

    def test_assemble_still_rejects_a_real_mismatch(self):
        with self.assertRaisesRegex(ValueError, 'base atlas must match'):
            self.assemble_case(1e-3)

    def part_case(self, offset):
        vertices = np.array([[0., 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
        mesh = np.array([[0, 1, 2], [0, 2, 3]])
        atlas = np.array([[0., 0], [1, 0], [1, 1], [0, 1]])
        polygons = np.array([[0, 1, 2], [0, 2, 3]])

        def load(path):
            if str(path).endswith('base.obj'):
                return vertices, mesh, polygons, atlas
            return vertices + offset, polygons, polygons, np.zeros_like(atlas)

        with patch.object(planner.cut.metrics, 'load_obj', side_effect=load), \
                patch.object(planner.cut.panels, 'evaluate', return_value={'charts': 2}):
            return planner.assemble(vertices, mesh, {'cap': np.array([0, 1])},
                                    dict(parts={'cap': dict(winner='cap_00')}),
                                    Path('.'), base=Path('base.obj'), blender=None)

    def test_part_guard_uses_the_same_round_trip_tolerance(self):
        with np.errstate(divide='ignore'):
            with self.assertRaisesRegex(ValueError, 'invalid chart area'):
                self.part_case(4e-7)      # geometry guard passed, area check stopped it
            with self.assertRaisesRegex(ValueError, 'candidate geometry mismatch'):
                self.part_case(1e-3)


if __name__ == '__main__':
    unittest.main()
