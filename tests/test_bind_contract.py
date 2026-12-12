# -*- coding: utf-8 -*-
"""test_bind_contract.py — 钉住判词边界（不跑 bpy）。"""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bind import bind_contract as bc


class TestVerdict(unittest.TestCase):
    def test_no_bind_first(self):
        self.assertEqual(bc.verdict_of([{"mesh": "Body_hair"}], 0, 0.0), "FAIL_NO_BIND")

    def test_ok_no_sample(self):
        self.assertEqual(bc.verdict_of([], 0, 0.0), "OK")

    def test_contract_ok(self):
        self.assertEqual(bc.verdict_of([], 4455, 0.0), "OK")

    def test_contract_boundary(self):
        self.assertEqual(bc.verdict_of([], 100, 0.05), "OK")
        self.assertEqual(bc.verdict_of([], 100, 0.06), "FAIL_CONTRACT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
