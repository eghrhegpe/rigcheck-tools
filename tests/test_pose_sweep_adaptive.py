# -*- coding: utf-8 -*-
"""自适应姿态扫描规划器（core.sweep.refine_plan）纯函数测试。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.sweep import refine_plan  # noqa: E402


def _row(bone, x, z, p999, ratio=None, cls="cloth", part="p"):
    return {"bone": bone, "x": x, "z": z, "p999": p999,
            "ratio": p999 if ratio is None else ratio, "class": cls, "part": part}


class RefinePlanTest(unittest.TestCase):
    def test_empty_and_disabled(self):
        self.assertEqual(refine_plan([], [-30, 0, 30], [-30, 0, 30]), [])
        self.assertEqual(refine_plan([_row("b", 0, 0, 2.0)], [-30, 0, 30], [-30, 0, 30],
                                     max_points=0), [])

    def test_interior_cell_midpoints(self):
        xs = [-30, 0, 30]
        rows = [_row("DEF-upper_arm.L", 0, 0, 5.0)]
        plan = refine_plan(rows, xs, xs, top_k=1, max_points=8)
        self.assertEqual(len(plan), 8)
        self.assertEqual(set(plan), {
            ("DEF-upper_arm.L", -15.0, 0.0), ("DEF-upper_arm.L", 15.0, 0.0),
            ("DEF-upper_arm.L", 0.0, -15.0), ("DEF-upper_arm.L", 0.0, 15.0),
            ("DEF-upper_arm.L", -15.0, -15.0), ("DEF-upper_arm.L", -15.0, 15.0),
            ("DEF-upper_arm.L", 15.0, -15.0), ("DEF-upper_arm.L", 15.0, 15.0),
        })
        self.assertTrue(all(p[1] in (-15.0, 15.0) or p[2] in (-15.0, 15.0) for p in plan))

    def test_boundary_cell_not_extrapolated(self):
        plan = refine_plan([_row("b", -30, -30, 5.0)], [-30, 0, 30], [-30, 0, 30],
                           top_k=1, max_points=8)
        self.assertEqual(set(plan), {("b", -15.0, -30.0), ("b", -30.0, -15.0),
                                     ("b", -15.0, -15.0)})
        self.assertTrue(all(-30.0 <= x <= 30.0 and -30.0 <= z <= 30.0 for _b, x, z in plan))

    def test_per_class_seed_and_dedup(self):
        rows = [
            _row("b", 0, 0, 9.0, cls="cloth", part="cloth"),
            _row("b", 0, 0, 4.0, cls="cloth", part="cloth2"),
            _row("b", 30, 30, 7.0, cls="skin", part="skin"),
            _row("b", -30, 0, 2.0, cls="hair", part="hair"),
            _row("b", 0, -30, 2.0, cls="hair", part="hair2"),
        ]
        xs = [-30, 0, 30]
        plan = refine_plan(rows, xs, xs, top_k=1, max_points=24)
        bones = {b for b, _x, _z in plan}
        self.assertEqual(bones, {"b"})
        self.assertEqual(len(plan), len(set(plan)))
        # cloth 种子 (0,0)、skin (30,30)、hair 并列取稳定排序第一 (-30,0) 都应有邻接中点
        self.assertIn(("b", -15.0, 0.0), plan)
        self.assertIn(("b", 15.0, 15.0), plan)

    def test_no_existing_grid_points_and_deterministic_cap(self):
        xs = [-60, -30, 0, 30, 60]
        rows = [_row("b", 30, -30, 3.0), _row("b", -60, 60, 2.0, cls="skin", part="s")]
        p1 = refine_plan(rows, xs, xs, top_k=2, max_points=3)
        p2 = refine_plan(rows, xs, xs, top_k=2, max_points=3)
        self.assertEqual(p1, p2)
        self.assertEqual(len(p1), 3)
        existing = {("b", 30.0, -30.0), ("b", -60.0, 60.0)}
        for _b, x, z in p1:
            self.assertNotIn((_b, x, z), existing)
            self.assertTrue(-60.0 <= x <= 60.0 and -60.0 <= z <= 60.0)
            self.assertTrue(x not in (-60.0, -30.0, 0.0, 30.0, 60.0)
                            or z not in (-60.0, -30.0, 0.0, 30.0, 60.0))

    def test_ignores_malformed_rows_without_crashing(self):
        rows = [{"bone": "b", "x": 0, "z": 0, "p999": 3.0, "class": "cloth", "part": "p"},
                {"bone": "bad"}]
        plan = refine_plan(rows, [-30, 0, 30], [-30, 0, 30], top_k=1, max_points=4)
        self.assertEqual(len(plan), 4)


if __name__ == "__main__":
    unittest.main()