# -*- coding: utf-8 -*-
"""test_bind_contract.py — 钉住判词边界（不跑 bpy）。

2026-12-19（锐评整改 P0）：零样本 / 全 SKIP 都不许判 OK——
「没有发现错误」≠「已经证明正确」：
    samples == 0                  → UNTESTED
    整批没有一条有效探针          → UNTESTED
    部分探针缺失（有 OK 也有 SKIP）→ PASS_WITH_LIMITS
"""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bind import bind_contract as bc


class TestVerdict(unittest.TestCase):
    def test_no_bind_first(self):
        self.assertEqual(bc.verdict_of([{"mesh": "Body_hair"}], 0, 0.0), "FAIL_NO_BIND")

    def test_zero_samples_is_untested_not_ok(self):
        self.assertEqual(bc.verdict_of([], 0, 0.0), "UNTESTED")

    def test_contract_ok(self):
        self.assertEqual(bc.verdict_of([], 4455, 0.0), "OK")

    def test_contract_boundary(self):
        self.assertEqual(bc.verdict_of([], 100, 0.05), "OK")
        self.assertEqual(bc.verdict_of([], 100, 0.06), "FAIL_CONTRACT")


class TestBatchVerdict(unittest.TestCase):
    def test_all_no_bone_is_untested(self):
        rows = [{"bone": b, "verdict": "SKIP_NO_BONE"} for b in ("head", "thigh_fk.L")]
        self.assertEqual(bc.batch_verdict(rows), "UNTESTED")

    def test_all_skipped_mix_is_untested(self):
        rows = [{"bone": "head", "verdict": "SKIP_NO_BONE"},
                {"bone": "thigh_fk.L", "verdict": "SKIP_NO_DEFORM"},
                {"bone": "spine_fk.002", "verdict": "UNTESTED"}]
        self.assertEqual(bc.batch_verdict(rows), "UNTESTED")

    def test_fail_beats_everything(self):
        rows = [{"bone": "head", "verdict": "FAIL_CONTRACT"},
                {"bone": "thigh_fk.L", "verdict": "SKIP_NO_BONE"}]
        self.assertEqual(bc.batch_verdict(rows), "FAIL")

    def test_partial_probe_missing_is_pass_with_limits(self):
        rows = [{"bone": "head", "verdict": "OK"},
                {"bone": "thigh_fk.L", "verdict": "SKIP_NO_BONE"}]
        self.assertEqual(bc.batch_verdict(rows), "PASS_WITH_LIMITS")

    def test_zero_sample_probe_is_limit_not_pass(self):
        rows = [{"bone": "head", "verdict": "OK"},
                {"bone": "forearm_fk.L", "verdict": "UNTESTED"}]
        self.assertEqual(bc.batch_verdict(rows), "PASS_WITH_LIMITS")

    def test_all_effective_ok(self):
        rows = [{"bone": "head", "verdict": "OK"},
                {"bone": "thigh_fk.L", "verdict": "OK"}]
        self.assertEqual(bc.batch_verdict(rows), "OK")

    def test_effective_count_matches_batch_verdict(self):
        rows = [{"bone": "head", "verdict": "OK"},
                {"bone": "thigh_fk.L", "verdict": "UNTESTED"},
                {"bone": "forearm_fk.L", "verdict": "SKIP_NO_BONE"}]
        self.assertEqual(len(bc.effective_results(rows)), 1)


class TestConvergence(unittest.TestCase):
    def test_custom_control_bones_are_candidates(self):
        names = ["torso", "root", "chest", "upper_arm_fk.L",
                 "DEF-spine", "ORG-x", "MCH-y", "VIS-z", "WGT-a"]
        got = bc.coverage_candidates(names)
        self.assertEqual(got, ["torso", "root", "chest", "upper_arm_fk.L"])

    def test_batch_coverage_counts_effective_not_functional(self):
        rows = [{"bone": "head", "verdict": "OK"},
                {"bone": "thigh_fk.L", "verdict": "UNTESTED"},
                {"bone": "forearm_fk.L", "verdict": "SKIP_NO_DEFORM"},
                {"bone": "spine_fk.002", "verdict": "SKIP_NO_BONE"}]
        cnt = bc.batch_coverage_counts(rows)
        self.assertEqual(cnt["covered"], 1)
        self.assertEqual(cnt["with_bone"], 3)
        self.assertEqual(cnt["skipped"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
