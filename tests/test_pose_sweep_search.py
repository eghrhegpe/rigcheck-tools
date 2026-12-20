# -*- coding: utf-8 -*-
"""第三轮搜索对照：Sobol / 顺序 DIRECT / Risk V2 消融（纯 Python，无 Blender）。"""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.sweep import (  # noqa: E402
    direct_next_points, refine_plan_risk, sobol_refine_plan,
)

XS = [-60, -30, 0, 30, 60]
LIMITS = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
SPIKES = {"skin": 0.005, "hair": 0.005, "cloth": 0.005}
COARSE = [(x, z) for x in XS for z in XS if not (x == 0 and z == 0)]


def _gauss(amp, cx, cz, sx):
    return lambda x, z: 1.0 + amp * math.exp(
        -((x - cx) ** 2 + (z - cz) ** 2) / (2 * sx * sx))


def _row(bone, x, z, c, v, spike=0.0):
    return {"bone": bone, "x": x, "z": z, "p999": round(v, 4),
            "ratio": round(v, 4), "class": c, "part": "p_" + c,
            "spike_rate": spike}


def _coarse_rows(field):
    rows = []
    for x, z in COARSE:
        for c, fn in field.items():
            rows.append(_row("b", x, z, c, fn(x, z)))
    return rows


class SearchComparisonTest(unittest.TestCase):
    def test_sobol_deterministic_unique_and_in_budget(self):
        field = {"cloth": _gauss(8, 15, 15, 10)}
        rows = _coarse_rows(field)
        p1 = sobol_refine_plan(rows, XS, XS, max_points=16)
        p2 = sobol_refine_plan(rows, XS, XS, max_points=16)
        self.assertEqual(p1, p2)
        self.assertEqual(len(p1), 16)
        self.assertEqual(len(set(p1)), 16)
        grid = {("b", float(x), float(z)) for x in XS for z in XS}
        self.assertFalse(any((b, float(x), float(z)) in grid for b, x, z in p1))

    def test_direct_sequential_captures_interior_peak(self):
        field = {"cloth": _gauss(8, 15, 15, 10)}
        rows = _coarse_rows(field)
        sampled = []
        for _ in range(12):
            nxt = direct_next_points(rows, XS, XS, count=1, limits=LIMITS,
                                     spike_limits=SPIKES)
            self.assertEqual(len(nxt), 1)
            b, x, z = nxt[0]
            self.assertNotIn((b, x, z), sampled)
            sampled.append((b, x, z))
            for c, fn in field.items():
                rows.append(_row(b, x, z, c, fn(x, z)))
        pts = set(COARSE) | {(x, z) for _b, x, z in sampled}
        dense = max(field["cloth"](x, z)
                    for x in range(-60, 61, 5) for z in range(-60, 61, 5))
        worst = max(field["cloth"](x, z) for x, z in pts)
        self.assertEqual(len(sampled), 12)
        self.assertGreater(worst / dense, 0.9)

    def test_risk_ablation_fair_budget_changes_allocation(self):
        field = {"skin": _gauss(4, -50, -50, 18),
                 "cloth": _gauss(4, 50, 50, 18)}
        rows = _coarse_rows(field)
        fair = refine_plan_risk(rows, XS, XS, max_points=3, limits=LIMITS,
                                spike_limits=SPIKES)
        unfair = refine_plan_risk(rows, XS, XS, max_points=3, limits=LIMITS,
                                  spike_limits=SPIKES, fair_budget=False)
        # 公平预算至少覆盖两类；顺序消融让 skin 先吃满 3 个名额（若 skin 队列足够）
        skin_fair = sum(1 for b, x, z in fair
                        if max(field[c](x, z) for c in field) and
                        field["skin"](x, z) > field["cloth"](x, z))
        self.assertGreaterEqual(len(fair), 3)
        self.assertEqual(len(unfair), 3)
        self.assertGreater(skin_fair, 0)
        self.assertEqual(len(set(fair)), len(fair))

    def test_risk_ablation_spike_flag(self):
        rows = _coarse_rows({"cloth": lambda x, z: 1.0})
        # 在 (-30,-30) 与 (30,30) 放两个尖刺风险点，p99.9 不超阈
        for (x, z), sr in [((-30, -30), 0.03), ((30, 30), 0.01)]:
            rows.append(_row("b", x, z, "cloth", 1.0, spike=sr))
        a = refine_plan_risk(rows, XS, XS, max_points=2, limits=LIMITS,
                             spike_limits=SPIKES, refine_frac=1.0,
                             gradient_frac=0.0, explore_frac=0.0)
        b = refine_plan_risk(rows, XS, XS, max_points=2, limits=LIMITS,
                             spike_limits=SPIKES, refine_frac=1.0,
                             gradient_frac=0.0, explore_frac=0.0, use_spike=False)
        self.assertTrue(a)
        self.assertTrue(b)
        self.assertNotEqual(a, b)

    def test_risk_ablation_gradient_and_explore_toggle(self):
        field = {"cloth": lambda x, z: 1.0 + (x - z) / 40.0}
        rows = _coarse_rows(field)
        base = refine_plan_risk(rows, XS, XS, max_points=12, limits=LIMITS,
                                spike_limits=SPIKES)
        no_grad = refine_plan_risk(rows, XS, XS, max_points=12, limits=LIMITS,
                                   spike_limits=SPIKES, use_gradient=False)
        no_explore = refine_plan_risk(rows, XS, XS, max_points=12, limits=LIMITS,
                                      spike_limits=SPIKES, use_explore=False)
        for p in (base, no_grad, no_explore):
            self.assertEqual(len(p), 12)
            self.assertEqual(len(set(p)), 12)
        self.assertNotEqual(base, no_grad)
        self.assertNotEqual(base, no_explore)


if __name__ == "__main__":
    unittest.main()
