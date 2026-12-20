# -*- coding: utf-8 -*-
"""合成风险场对照：角点峰值 / 内部孤立峰值 / 狭长风险带 / 多峰竞争（纯 Python）。

采样预算统一为粗网格 24 姿态 + 12 个加密姿态 = 36 姿态；密集参考为 5° 网格 624 姿态。
指标：最坏峰值捕获率 R = 搜索最坏读数 / 密集参考最坏读数；门禁召回率按类别阈值判定。
"""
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

XS = [-60, -30, 0, 30, 60]
LIMITS = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
SPIKES = {"skin": 0.005, "hair": 0.005, "cloth": 0.005}
COARSE = [(x, z) for x in XS for z in XS if not (x == 0 and z == 0)]
DENSE = [(-60 + i * 5, -60 + j * 5) for i in range(25) for j in range(25)]


def _gauss(amp, cx, cz, sx, sz=None):
    sz = sz or sx
    return lambda x, z: 1.0 + amp * math.exp(
        -((x - cx) ** 2 / (2 * sx * sx) + (z - cz) ** 2 / (2 * sz * sz)))


def _rows(classes, field):
    rows = []
    for x in XS:
        for z in XS:
            if x == 0 and z == 0:
                continue
            for c in classes:
                v = round(field[c](x, z), 4)
                rows.append({"bone": "b", "x": x, "z": z, "p999": v, "ratio": v,
                             "class": c, "part": "p_" + c, "spike_rate": 0.0})
    return rows


def _plans(rows):
    return {
        "coarse": [],
        "uniform": uniform_refine_plan(rows, XS, XS, max_points=12),
        "v1": refine_plan(rows, XS, XS, top_k=3, max_points=12),
        "v2": refine_plan_risk(rows, XS, XS, top_k=3, max_points=12,
                               limits=LIMITS, spike_limits=SPIKES),
    }


def _evaluate(field, plan):
    classes = list(field)
    dense = {c: max(field[c](x, z) for x, z in DENSE) for c in classes}
    pts = set(COARSE) | {(x, z) for _b, x, z in plan}
    worst = {c: max(field[c](x, z) for x, z in pts) for c in classes}
    cap = {c: worst[c] / dense[c] for c in classes}
    recall = {c: bool(worst[c] > LIMITS[c]) for c in classes}
    return dense, worst, cap, recall


FIELDS = {
    # 角点峰值：粗网格本身就能看到（典型边界情况）
    "boundary": {"cloth": _gauss(8, -60, 60, 18)},
    # 内部峰值：峰在粗格之间
    "interior": {"cloth": _gauss(8, 15, 15, 10)},
    # 内部孤立峰值：粗网格高区在主峰，另一处隐蔽峰值在未见单元中心
    "isolated": {"cloth": lambda x, z: max(_gauss(10, -60, -60, 30)(x, z),
                                           _gauss(12, 45, 45,10)(x, z))},
    # 狭长风险带：沿斜向偏移带（不经过粗格）
    "ridge": {"cloth": lambda x, z: 1.0 + 8.0 * math.exp(
        -((x - z - 15) ** 2) / (2 * 6 * 6))},
    # 多峰竞争：三类各有峰，cloth 峰只在精化后越过门禁阈值
    "multi": {
        "skin": _gauss(8, -50, -50, 18),
        "hair": _gauss(7, 50, -50, 18),
        "cloth": _gauss(2.2, 0, 50, 15),
    },
}


class SyntheticRiskFieldTest(unittest.TestCase):
    def setUp(self):
        self.rows = {name: _rows(list(field), field) for name, field in FIELDS.items()}
        self.plans = {name: _plans(rows) for name, rows in self.rows.items()}
        self.results = {}
        for name, field in FIELDS.items():
            self.results[name] = {
                k: _evaluate(field, plan) for k, plan in self.plans[name].items()
            }

    def test_boundary_peak_baseline(self):
        _d, _w, cap, rec = self.results["boundary"]["v2"]
        self.assertAlmostEqual(cap["cloth"], 1.0, places=3)
        self.assertTrue(rec["cloth"])
        self.assertEqual(len(self.plans["boundary"]["v2"]), 12)

    def test_interior_peak_v2_beats_uniform(self):
        cap_u = self.results["interior"]["uniform"][2]["cloth"]
        cap_v2 = self.results["interior"]["v2"][2]["cloth"]
        self.assertLess(cap_u, 0.5)
        self.assertAlmostEqual(cap_v2, 1.0, places=3)

    def test_isolated_peak_second_gen_beats_first(self):
        cap_v1 = self.results["isolated"]["v1"][2]["cloth"]
        cap_v2 = self.results["isolated"]["v2"][2]["cloth"]
        self.assertLess(cap_v1, 0.9)
        self.assertGreaterEqual(cap_v2, 0.99)
        self.assertGreater(cap_v2, cap_v1 + 0.1)

    def test_ridge_band_capture(self):
        cap_c = self.results["ridge"]["coarse"][2]["cloth"]
        cap_v2 = self.results["ridge"]["v2"][2]["cloth"]
        self.assertLess(cap_c, 0.5)
        self.assertGreaterEqual(cap_v2, 0.95)

    def test_multi_class_fairness_and_gate_recall(self):
        _d, _w, _cap, rec_v1 = self.results["multi"]["v1"]
        _d2, _w2, _cap2, rec_u = self.results["multi"]["uniform"]
        _d3, _w3, cap_v2, rec_v2 = self.results["multi"]["v2"]
        self.assertFalse(rec_v1["cloth"])
        self.assertFalse(rec_u["cloth"])
        self.assertTrue(rec_v2["cloth"])
        self.assertTrue(all(rec_v2.values()))
        self.assertGreaterEqual(min(cap_v2.values()), 0.84)

    def test_suite_gate_recall_v2_dominates(self):
        def recall(strategy):
            tp = fn = 0
            for name, field in FIELDS.items():
                classes = list(field)
                _d, _w, _cap, rec = self.results[name][strategy]
                dense = self.results[name][strategy][0]
                for c in classes:
                    if dense[c] > LIMITS[c]:
                        if rec[c]:
                            tp += 1
                        else:
                            fn += 1
            return tp, fn, tp / max(tp + fn, 1)

        _tp2, fn2, r2 = recall("v2")
        _tp1, fn1, r1 = recall("v1")
        _tpu, fnu, ru = recall("uniform")
        self.assertEqual(fn2, 0, "第二代在所有密集参考超标类别上都应命中")
        self.assertEqual(r2, 1.0)
        self.assertGreater(r2, r1)
        self.assertGreater(r1, ru)
        self.assertLessEqual(fn1, 2)
        self.assertGreaterEqual(fnu, 2)

    def test_no_duplicate_or_grid_points_in_suite(self):
        grid = {("b", float(x), float(z)) for x in XS for z in XS}
        for name, plans in self.plans.items():
            for k in ("uniform", "v1", "v2"):
                plan = plans[k]
                self.assertEqual(len(plan), len(set(plan)), (name, k))
                for b, x, z in plan:
                    self.assertNotIn((b, float(x), float(z)), grid, (name, k))


if __name__ == "__main__":
    unittest.main()