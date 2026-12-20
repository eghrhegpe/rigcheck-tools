# -*- coding: utf-8 -*-
"""阈值单源度的负控与棘轮（12-13，Gate C）。

背景：check_thresholds.py 9 条阈值、读数一直 rc=0，但它**从没被任何东西调用**
（不在 CI / run.py / 测试里）——一个没人跑的闸，等于没有。本测试做两件事：
  1. 负控：造散落/重复定义，summarize + judge 必须报出来（否则判据写错也没人知道）
  2. 棘轮：真树的字面量总数冻结，新增即红
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.lint import check_thresholds as ct  # noqa: E402


def _hit(raw, const=False, lit=False):
    return {"file": "x.py", "line": 1, "raw": raw, "text": raw.strip()[:96],
            "has_const": const, "has_lit": lit, "has_hint": False}


class ThresholdJudgeTest(unittest.TestCase):

    def test_clean_single_source_is_green(self):
        rows = [ct.summarize("gate_pct", [_hit("GATE_HEIGHT_RATIO = 0.009", const=True),
                                         _hit("h = GATE_HEIGHT_RATIO * H", const=True)])]
        self.assertEqual(rows[0]["status"], "CLEAN")
        self.assertEqual(ct.judge(rows, base=None)["violations"], [])

    def test_literal_spread_is_red(self):
        rows = [ct.summarize("gate_pct", [_hit("GATE_HEIGHT_RATIO = 0.009", const=True),
                                         _hit("gate = 0.009 * H", lit=True)])]
        self.assertEqual(rows[0]["status"], "LITERAL_SPREAD")
        self.assertTrue(any("gate_pct" in v for v in ct.judge(rows, base=None)["violations"]))

    def test_dup_def_is_red(self):
        rows = [ct.summarize("gate_pct", [_hit("GATE_HEIGHT_RATIO = 0.009", const=True),
                                         _hit("GATE_HEIGHT_RATIO = 0.0095", const=True)])]
        self.assertEqual(rows[0]["status"], "DUP_DEF")
        self.assertTrue(ct.judge(rows, base=None)["violations"])

    def test_literal_total_growth_is_red(self):
        rows = [ct.summarize("gate_pct", [_hit("GATE_HEIGHT_RATIO = 0.009", const=True),
                                         _hit("gate = 0.009 * H", lit=True)])]
        rep = ct.judge(rows, base={"literal_total": 0, "per_name": {"gate_pct": 0}})
        self.assertEqual(rep["literal_total"], 1)
        self.assertTrue(any("字面量" in v for v in rep["violations"]))

    def test_const_values_resolve_after_layout(self):
        for meta in ct.THRESHOLDS.values():
            name = meta.get("const")
            if name:
                self.assertIsNotNone(ct.const_value(name), name)

    def test_live_tree_has_no_failing_threshold(self):
        raw = ct.scan_all()
        rows = [ct.summarize(n, raw[n]) for n in ct.THRESHOLDS]
        rep = ct.judge(rows)
        self.assertEqual(rep["failing"], [], rep)
        self.assertEqual(rep["violations"], [], rep)


if __name__ == "__main__":
    unittest.main()
