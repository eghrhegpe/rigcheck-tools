# -*- coding: utf-8 -*-
"""test_ledgerdrift.py — 账本 verdict 方向性偏差的纯函数判据（docs/819）。

不测「有没有偏差」（那会随资产状态变），只测**方向判得对不对**：
账比屏松 → 乐观；同档 → 一致；账比屏紧 → 保守。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402


class T(unittest.TestCase):
    def test_optimistic(self):
        r = run.ledger_drift_rows([{"dir": "a", "status": "PASS_WITH_LIMITS", "verdict": "SPLIT_BLOCKED"}])
        self.assertEqual((r["book_optimistic"], r["same"], r["book_conservative"]), (1, 0, 0))

    def test_same(self):
        r = run.ledger_drift_rows([{"dir": "a", "status": "PASS", "verdict": "PASS"}])
        self.assertEqual(r["same"], 1)

    def test_conservative(self):
        r = run.ledger_drift_rows([{"dir": "a", "status": "PASS_NO_DEFORM", "verdict": "PASS"}])
        self.assertEqual(r["book_conservative"], 1)

    def test_missing_values_do_not_crash(self):
        r = run.ledger_drift_rows([{"dir": "a", "status": None, "verdict": None}])
        self.assertEqual(r["total"], 1)

    def test_rank_is_monotonic(self):
        self.assertGreater(run._LEDGER_RANK["PASS"], run._LEDGER_RANK["PASS_WITH_LIMITS"])
        self.assertGreater(run._LEDGER_RANK["PASS_WITH_LIMITS"], run._LEDGER_RANK["PASS_NO_DEFORM"])
        self.assertEqual(run._LEDGER_RANK.get("SPLIT_BLOCKED", 0), 0)


if __name__ == "__main__":
    ensure_utf8_stdio()
    unittest.main()
