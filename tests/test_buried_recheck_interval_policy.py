# -*- coding: utf-8 -*-
"""test_buried_recheck_interval_policy.py — 两段复采的区间口径契约。

新口径：每段用 α/2（双侧 97.5% Wilson），两段并集下对决定性判词给出 95% 家族置信
（union bound，不要求两段独立）。这里钉住：
  ① wilson 的 alpha 参数默认仍是 95%，单侧更严时区间更宽；
  ② recheck 的两次 estimate 都用 STAGE_ALPHA；
  ③ recheck 返回带 interval 元数据，且不改既有字段。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import buried_recheck as br  # noqa: E402


class BuriedRecheckIntervalPolicy(unittest.TestCase):
    def test_alpha_constants_and_wilson_monotonic(self):
        self.assertAlmostEqual(br.ALPHA, 0.05)
        self.assertAlmostEqual(br.STAGE_ALPHA, br.ALPHA / 2)
        lo95, hi95 = br.wilson(400, 10000, 1.0)
        lo975, hi975 = br.wilson(400, 10000, 1.0, alpha=br.STAGE_ALPHA)
        self.assertLess(lo975, lo95)
        self.assertGreater(hi975, hi95)
        # 默认 alpha 仍是 95%（既有调用方不悄悄变口径）
        self.assertEqual((lo95, hi95), br.wilson(400, 10000, 1.0, alpha=0.05))
        with self.assertRaises(ValueError):
            br.wilson(1, 10, 1.0, alpha=0.0)

    def test_recheck_uses_stage_alpha_for_both_estimates(self):
        calls = []
        first = dict(frac=.05, low=.045, high=.056)
        second = dict(frac=.052, low=.051, high=.056)
        def fake(src, tri, occ, n=2400, seed=66137, *, prefilter=True, alpha=br.ALPHA):
            calls.append((n, prefilter, alpha, seed))
            return first if len(calls) == 1 else second
        with patch.object(br, "estimate", side_effect=fake):
            res = br.recheck(None, None, None, .05)
        self.assertEqual(calls, [(br.STAGE1_POINTS, False, br.STAGE_ALPHA, br.SEED),
                                 (br.STAGE2_POINTS, True, br.STAGE_ALPHA, br.STAGE2_SEED)])
        self.assertNotEqual(br.SEED, br.STAGE2_SEED)
        self.assertEqual(res["status"], "above")
        self.assertEqual(res["interval"]["alpha"], br.ALPHA)
        self.assertEqual(res["interval"]["stage_alpha"], br.STAGE_ALPHA)
        self.assertIn("union", res["interval"]["policy"])

    def test_budget_skip_result_still_carries_interval_policy(self):
        first = dict(frac=.05, low=.045, high=.056)
        with patch.object(br, "estimate", side_effect=[first, br.BudgetExceeded()]):
            res = br.recheck(None, None, None, .05)
        self.assertEqual(res["status"], "budget_skipped")
        self.assertEqual(res["interval"]["stage_alpha"], br.STAGE_ALPHA)

    def test_gate_report_carries_interval_policy(self):
        from tools.gate import g1gate
        d = g1gate._buried_area_recheck_report([], lambda _: None, "OK")
        pol = d["interval_policy"]
        self.assertAlmostEqual(pol["alpha"], br.ALPHA)
        self.assertAlmostEqual(pol["stage_alpha"], br.STAGE_ALPHA)
        self.assertIn("union", pol["policy"])

    def test_wilson_interval_matches_normal_z(self):
        lo, hi = br.wilson(500, 10000, 1.0, alpha=br.STAGE_ALPHA)
        # 97.5% 双侧 → z≈2.2414：区间应明显宽于 95% 的 z≈1.96
        mid = (lo + hi) / 2
        width975 = hi - lo
        lo95, hi95 = br.wilson(500, 10000, 1.0)
        self.assertGreater(width975, (hi95 - lo95) * 1.1)
        self.assertAlmostEqual(mid, (lo95 + hi95) / 2, places=3)


if __name__ == "__main__":
    unittest.main(verbosity=2)