# -*- coding: utf-8 -*-
"""GT 判词：两套参数只差在阈值上的表现，读数→分数必须是纯函数。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from skirt import skirt_gt as G    # noqa: E402
from infrastructure.registry import criteria  # noqa: E402  （判据模块已迁 infrastructure/registry/）


class GtJudge(unittest.TestCase):
    def test_all_good_is_full(self):
        r = G.judge(0.0, 1.0, 0.0, 1.0)
        self.assertEqual(r["level"], "PASS")
        self.assertEqual(r["score"], 100.0)

    def test_eating_legs_costs_by_excess(self):
        ok = G.judge(0.05, 0.9, 0.2, 0.75)
        bad = G.judge(0.35, 0.9, 0.2, 0.75)
        self.assertEqual(ok["score"], 100.0)
        self.assertEqual(G.judge(0.15, 0.9, 0.2, 0.75)["level"], "PASS")  # 小偏差不判 WARN
        self.assertLess(bad["score"], ok["score"])
        self.assertEqual(bad["level"], "WARN")

    def test_low_coverage_and_iou_both_dock(self):
        # 扣分 = weight × 越线量（不是一刀切满额）：覆盖率 0.9→0.5 扣 12，IoU 0.75→0.5 扣 5
        r = G.judge(0.0, 0.5, 0.0, 0.5)
        self.assertAlmostEqual(r["score"], 100 - 30 * 0.4 - 20 * 0.25, places=6)
        self.assertEqual(r["level"], "WARN")
        self.assertLess(G.judge(0.0, 0.0, 0.0, 0.0)["score"], r["score"])

    def test_missing_metric_fails_closed(self):
        c = G.crit()
        ev = criteria.evaluate(c, {"eat_legs": 0.0})
        self.assertTrue(ev["missing"])
        self.assertIn("coverage", ev["missing"])

    def test_claim_profiles_are_config_not_literals(self):
        ps = G.claim_profiles()
        self.assertEqual([n for n, _ in ps], ["默认", "标定"])
        self.assertEqual(ps[0][1], (2.2, 1.25, -0.01, 0.16))
        self.assertEqual(ps[1][1], (1.8, 1.0, -0.02, 0.10))

    def test_hash_stable(self):
        self.assertEqual(G.judge(0, 1, 0, 1)["criteria_hash"], G.judge(1, 0, 1, 0)["criteria_hash"])


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
