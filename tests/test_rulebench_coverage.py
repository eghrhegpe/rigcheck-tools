# -*- coding: utf-8 -*-
"""rulebench 覆盖率棘轮的负控（12-13，Gate B）。

背景：17/46 条规则有负控，其余 29 条「即使判据写错、永远不再命中」也不会有人发现。
本闸只做一件事：把 29 这个数**冻结成上限**，新增无尺规则即红；覆盖率只许升。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rulebench as rb  # noqa: E402

BASE = {"no_control": ["a", "b"], "min_coverage": 0.4}


class CoverageGateTest(unittest.TestCase):

    def test_new_uncovered_rule_is_red(self):
        rules = ["a", "b", "c", "brand-new"]
        controls = {"a": "tests/x.py", "b": "tests/y.py"}
        no_control = {"c": "理由", "brand-new": "理由"}
        rep = rb.coverage_report(rules, controls, no_control,
                                 base={"no_control": ["a", "b", "c"], "min_coverage": 0.0})
        self.assertIn("brand-new", rep["new"])
        self.assertTrue(rb.coverage_violations(rep))

    def test_frozen_shrink_is_a_note_not_a_red(self):
        rules = ["a"]
        controls = {"a": "tests/x.py"}
        no_control = {"b": "理由"}
        rep = rb.coverage_report(rules, controls, no_control, base=BASE)
        self.assertEqual(rep["new"], [])
        self.assertEqual(rep["fixed"], ["a"])  # 已不在 no_control 里 → 提示下调基线
        self.assertEqual(rb.coverage_violations(rep), [])

    def test_coverage_below_baseline_is_red(self):
        rules = ["a", "b", "c", "d"]
        controls = {"a": "tests/x.py"}
        no_control = {"b": "r", "c": "r", "d": "r"}
        rep = rb.coverage_report(rules, controls, no_control, base={"no_control": ["b", "c", "d"],
                                                                   "min_coverage": 0.5})
        self.assertEqual(rep["ratio"], 0.25)
        self.assertTrue(any("覆盖" in v for v in rb.coverage_violations(rep)))

    def test_blank_reason_is_red(self):
        rules = ["a", "b"]
        controls = {"a": "tests/x.py"}
        rep = rb.coverage_report(rules, controls, {"b": "  "}, base=BASE)
        self.assertTrue(any("理由" in v for v in rb.coverage_violations(rep)))

    def test_control_for_missing_rule_is_red(self):
        rules = ["a"]
        controls = {"a": "tests/x.py", "gone": "tests/z.py"}
        rep = rb.coverage_report(rules, controls, {}, base={"no_control": [], "min_coverage": 0.0})
        self.assertTrue(any("gone" in v for v in rb.coverage_violations(rep)))

    def test_live_tree_within_baseline(self):
        rep = rb.coverage_report()
        self.assertEqual(rb.coverage_violations(rep), [], rep)


if __name__ == "__main__":
    unittest.main()
