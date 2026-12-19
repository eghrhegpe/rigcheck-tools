"""Controls for geometry-only discovery, fair candidate selection and fallback."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uv import uv_auto_plan as planner


def row(name, values, geometry='OK', semantic='PASS'):
    return dict(name=name, geometry=geometry, semantic=semantic,
                metrics=dict(zip(planner.OBJECTIVES, values)))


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


if __name__ == '__main__':
    unittest.main()
