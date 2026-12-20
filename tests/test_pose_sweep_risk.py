# -*- coding: utf-8 -*-
"""第二代风险搜索规划器（core.sweep.refine_plan_risk / uniform_refine_plan）测试。"""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.sweep import (  # noqa: E402
    refine_plan, refine_plan_risk, uniform_refine_plan,
)


def _row(bone, x, z, p999, cls="cloth", part="p", spike=0.0, ratio=None):
    return {"bone": bone, "x": x, "z": z, "p999": p999,
            "ratio": p999 if ratio is None else ratio, "class": cls,
            "part": part, "spike_rate": spike}


LIMITS = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
SPIKE = {"skin": 0.005, "hair": 0.005, "cloth": 0.005}


class RiskPlanTest(unittest.TestCase):
    def _plan(self, rows, xs=None, zs=None, **kw):
        xs = xs or [-30, 0, 30]
        zs = zs or xs
        kw.setdefault("limits", LIMITS)
        kw.setdefault("spike_limits", SPIKE)
        return refine_plan_risk(rows, xs, zs, **kw)

    def test_nonfinite_rows_and_axes_ignored(self):
        rows = [
            _row("b", float("nan"), 0, 5.0),
            _row("b", 0, float("inf"), 5.0),
            _row("b", 0, 0, float("nan")),
            _row("b", 0, 0, float("inf")),
            _row("b", 0, 0, 2.0, spike=float("nan")),
            _row("b", 0, 30, 3.0),  # 唯一有效行
        ]
        plan = self._plan(rows, [-30, 0, 30, float("nan"), float("inf")],
                          [-30, 0, 30], max_points=4)
        self.assertTrue(plan)
        self.assertEqual(len(plan), len(set(plan)))
        self.assertTrue(all(math.isfinite(x) and math.isfinite(z) for _b, x, z in plan))
        self.assertTrue(all(-30.0 <= x <= 30.0 and -30.0 <= z <= 30.0 for _b, x, z in plan))
        self.assertEqual(self._plan([], max_points=4), [])

    def test_pose_aggregation_prevents_part_slot_waste(self):
        xs = [-30, 0, 30]
        rows = [
            _row("b", -30, 30, 9.0, part="a"),
            _row("b", -30, 30, 8.0, part="b"),
            _row("b", -30, 30, 7.0, part="c"),
            _row("b", 30, -30, 6.0, part="d"),
        ]
        plan = self._plan(rows, xs, xs, top_k=2, max_points=12)
        near_b = {("b", 15.0, -30.0), ("b", 30.0, -15.0), ("b", 15.0, -15.0)}
        self.assertTrue(near_b & set(plan), plan)
        old = refine_plan(rows, xs, xs, top_k=2, max_points=12)
        self.assertFalse(near_b & set(old), "第一代未按姿态聚合，会把 Top K 浪费在同一格")

    def test_class_quotas_fair_when_budget_small(self):
        xs = [-30, 0, 30]
        rows = [
            _row("b", -30, -30, 9.9, cls="skin", part="skin"),
            _row("b", 30, -30, 8.0, cls="hair", part="hair"),
            _row("b", -30, 30, 7.0, cls="cloth", part="cloth"),
        ]
        plan = self._plan(rows, xs, xs, max_points=3, top_k=1)
        self.assertEqual(len(plan), 3)
        pts = {(x, z) for _b, x, z in plan}
        self.assertTrue(any(x <= -15 and z <= -15 for x, z in pts), pts)  # skin 角
        self.assertTrue(any(x >= 15 and z <= -15 for x, z in pts), pts)   # hair 角
        self.assertTrue(any(x <= -15 and z >= 15 for x, z in pts), pts)   # cloth 角
        old = refine_plan(rows, xs, xs, top_k=1, max_points=3)
        opts = {(x, z) for _b, x, z in old}
        self.assertFalse(any(x >= 15 and z <= -15 for x, z in opts))
        self.assertFalse(any(x <= -15 and z >= 15 for x, z in opts))

    def test_spike_risk_outranks_higher_p999(self):
        xs = [-30, 0, 30]
        rows = [
            _row("b", 0, 0, 2.0, spike=0.05),       # 尖刺超限 10 倍
            _row("b", 30, 30, 2.9, spike=0.0),      # p99.9 更高但无尖刺
        ]
        plan = self._plan(rows, xs, xs, max_points=1, top_k=1)
        self.assertEqual(len(plan), 1)
        b, x, z = plan[0]
        self.assertEqual(b, "b")
        self.assertTrue(abs(x) <= 15 and abs(z) <= 15, plan)
        old = refine_plan(rows, xs, xs, top_k=1, max_points=1)
        self.assertTrue(old and old[0][1] >= 15 and old[0][2] >= 15, old)

    def test_gradient_stage_samples_between_varying_risk(self):
        xs = [-30, 0, 30]
        rows = [
            _row("b", -30, -30, 9.0), _row("b", 0, -30, 5.0), _row("b", 30, -30, 5.0),
            _row("b", -30, 0, 5.0), _row("b", 0, 0, 5.0), _row("b", 30, 0, 5.0),
            _row("b", -30, 30, 5.0), _row("b", 0, 30, 5.0), _row("b", 30, 30, 1.0),
        ]
        plan = self._plan(rows, xs, xs, max_points=12, top_k=1)
        pts = {(x, z) for _b, x, z in plan}
        self.assertIn((15.0, 30.0), pts)
        self.assertIn((30.0, 15.0), pts)
        old = refine_plan(rows, xs, xs, top_k=1, max_points=12)
        self.assertNotIn(("b", 15.0, 30.0), old)

    def test_full_budget_unique_finite_and_deterministic(self):
        xs = [-60, -30, 0, 30, 60]
        zs = [-60, -30, 0, 30, 60]
        rows = []
        for i, x in enumerate(xs):
            for j, z in enumerate(zs):
                rows.append(_row("b", x, z, 1.0 + 0.07 * i + 0.11 * j))
        p1 = self._plan(rows, xs, zs, max_points=12, top_k=3)
        p2 = self._plan(rows, xs, zs, max_points=12, top_k=3)
        self.assertEqual(p1, p2)
        self.assertEqual(len(p1), 12)
        self.assertEqual(len(set(p1)), 12)
        grid = {(("b", float(x), float(z))) for x in xs for z in zs}
        for p in p1:
            self.assertNotIn(p, grid)
            self.assertTrue(math.isfinite(p[1]) and math.isfinite(p[2]))
            self.assertTrue(-60.0 <= p[1] <= 60.0 and -60.0 <= p[2] <= 60.0)

    def test_uniform_plan_same_budget_and_deterministic(self):
        xs = [-60, -30, 0, 30, 60]
        rows = [_row("b", 0, 0, 1.0)]
        p1 = uniform_refine_plan(rows, xs, xs, max_points=12)
        p2 = uniform_refine_plan(rows, xs, xs, max_points=12)
        self.assertEqual(p1, p2)
        self.assertEqual(len(p1), 12)
        self.assertEqual(len(set(p1)), 12)
        self.assertGreaterEqual(len({x for _b, x, _z in p1}), 4)
        self.assertGreaterEqual(len({z for _b, _x, z in p1}), 4)
        self.assertEqual(uniform_refine_plan(rows, xs, xs, max_points=0), [])


if __name__ == "__main__":
    unittest.main()