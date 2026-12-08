# -*- coding: utf-8 -*-
"""test_bind_contract.py — 钉住判词边界（不跑 bpy）。"""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bind_contract as bc


class TestVerdict(unittest.TestCase):
    def test_ok_zero(self):
        self.assertEqual(bc.verdict_of(4455, 0.0, 0.0, 0.0, 0, 0.0), "OK")

    def test_fail_no_binding(self):
        # a2 实测：mean 18.95mm，bad_ratio 0.94
        self.assertEqual(bc.verdict_of(2702, 18.954, 31.028, 34.064, 2540, 0.94), "FAIL_CONTRACT")

    def test_fail_no_sample(self):
        self.assertEqual(bc.verdict_of(0, 0.0, 0.0, 0.0, 0, 1.0), "FAIL_NO_SAMPLE")

    def test_boundary_ratio(self):
        self.assertEqual(bc.verdict_of(100, 1.0, 1.5, 2.0, 5, 0.05), "OK")
        self.assertEqual(bc.verdict_of(100, 1.0, 1.5, 2.0, 6, 0.06), "FAIL_CONTRACT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
