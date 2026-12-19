# -*- coding: utf-8 -*-
"""criteria_audit 的口径负控：**读**判词 ≠ **产出**判词。

背景（2026-12-13 实测）：
    core/quickcheck.py 里一行纯渲染条件
        if over > 0 and b["verdict"] in ("WARN", "BLOCKED"):
    被判据账本数成「新增 1 行判据」，CI 因此红。
    但那行的 WARN 是**在读已有结论**决定要不要多打一行说明，不是阈值判定。
    账本口径写的是「数字比较 + 判词」，这类「结论枚举比较」必须剔除，
    否则任何人给 verdict 加一个显示分支都会被记成"又写死一个阈值"。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from infrastructure.reports import criteria_audit as C  # noqa: E402


def hits(*lines):
    return C.scan_file(Path("fixture.py"), list(lines))


class VerdictComparisonIsNotACriterion(unittest.TestCase):
    def test_display_branch_on_verdict(self):
        self.assertEqual(hits(
            'b = rep["budget"]',
            'over = b["tri"] - b["tri_limit"]',
            'if over > 0 and b["verdict"] in ("WARN", "BLOCKED"):',
            '    print("超了")',
        ), [], "读 verdict 决定要不要多打一行，不是判据")

    def test_equality_on_verdict(self):
        self.assertEqual(hits(
            'if b["verdict"] == "FAIL":',
            '    return 1 if n > 3 else 0',
        ), [], "== \"FAIL\" 是转发结论")

    def test_inequality_on_verdict(self):
        self.assertEqual(hits(
            'if v != "WARN" and t < 5:',
            '    pass',
        ), [], "!= \"WARN\" 同样是读结论")


class RealCriteriaStillCounted(unittest.TestCase):
    def test_threshold_with_warn_wording(self):
        self.assertEqual(hits(
            'if penetration > 2:',
            '    print(f"WARN 穿模 {penetration:.2f}mm")',
        ), [1], "真判据：阈值 + 自己产出 WARN 文案")

    def test_threshold_with_fail_wording_same_line(self):
        self.assertEqual(hits(
            'if stretch > 1.18: print("FAIL 拉伸")',
        ), [1], "同一行阈值 + 判词仍要抓")

    def test_verdict_compare_oneline_with_real_threshold_elsewhere(self):
        self.assertEqual(hits(
            'if b["verdict"] in ("WARN",):',
            '    if over > 3:',
            '        print("WARN 超面数")',
        ), [2], "显示分支不算，但紧跟的真阈值要算")


if __name__ == "__main__":
    unittest.main(verbosity=2)
