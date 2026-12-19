# -*- coding: utf-8 -*-
"""test_fact_evidence_gap.py — 账本旧 ≠ 文档错。

CI 只 clone 账仓，status.json 比本机旧；于是 `{资产::tri}` 现算成 «未知资产»，
旧判词是「文档里的 49,777 过期了 → 跑 table --write」。照着做就是把占位符写进文档，
把「账本没同步」洗成「文档已更新」——正是最不该自动化的那类修复。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.docs import docgen  # noqa: E402

HAVE = "49,777"
GAP = "«未知资产：千恋万花-丛雨»"


class FactEvidenceGap(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("RIGCHECK_EVIDENCE_PARTIAL")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("RIGCHECK_EVIDENCE_PARTIAL", None)
        else:
            os.environ["RIGCHECK_EVIDENCE_PARTIAL"] = self._old

    def test_gap_when_partial_and_asset_missing(self):
        os.environ["RIGCHECK_EVIDENCE_PARTIAL"] = "1"
        self.assertTrue(docgen._fact_evidence_gap(HAVE, GAP))

    def test_judged_on_full_evidence(self):
        os.environ.pop("RIGCHECK_EVIDENCE_PARTIAL", None)
        self.assertFalse(docgen._fact_evidence_gap(HAVE, GAP))

    def test_both_unknown_is_still_a_doc_problem(self):
        """文档自己也没值：不是账本的事，照判。"""
        os.environ["RIGCHECK_EVIDENCE_PARTIAL"] = "1"
        self.assertFalse(docgen._fact_evidence_gap(GAP, GAP))

    def test_stale_number_with_known_asset_is_still_red(self):
        """账本有这件资产、只是数值变了：这才是真过期。"""
        os.environ["RIGCHECK_EVIDENCE_PARTIAL"] = "1"
        self.assertFalse(docgen._fact_evidence_gap(HAVE, "50,001"))


if __name__ == "__main__":
    unittest.main()
