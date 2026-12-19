# -*- coding: utf-8 -*-
"""证据摘要（五态）的负控（12-13，承接 docs/024）。

背景（用户判断）：CI 全绿只能证明「本次执行的检查通过了」，推不出
「skip_audit 接入了」「29 条无尺规则有效」「Blender 侧已验证」。这个脚本
把两者分开写：每个质量主张落一个状态，状态由**实际探测**得出，不许手填。

五态（互斥，且可以同时存在于一张表里）：
  EXECUTED        实际运行并通过
  UNPROVEN        没有足够证据（例如 29 条规则没有负控）
  SKIPPED         因环境/策略没执行（例如本机无 bpy）
  FAILED          已证实违反约束
  NOT_INTEGRATED  工具存在，但没接入当前流水线
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.gate import evidence_summary as es  # noqa: E402

CI = """
      - name: 干净检出三判据（cleanroom_audit --check）
        run: python main/_rigcheck/cleanroom_audit.py --check
      - name: 判据尺子（rulebench --check-coverage）
"""


class StateTest(unittest.TestCase):

    def test_wired_tool_is_executed(self):
        self.assertTrue(es.wired(CI, "cleanroom_audit.py"))
        self.assertEqual(es.state_of("cleanroom_audit.py", CI), "EXECUTED")

    def test_absent_tool_is_not_integrated(self):
        self.assertFalse(es.wired(CI, "tools/gate/skip_audit.py"))
        self.assertEqual(es.state_of("tools/gate/skip_audit.py", CI), "NOT_INTEGRATED")

    def test_comment_mention_is_not_wiring(self):
        """只出现在注释里的工具不算接入——这正是「装了但没被调用」的形态。"""
        ci = "# 以后要跑 tools/gate/skip_audit.py\n      - run: echo hi\n"
        self.assertFalse(es.wired(ci, "tools/gate/skip_audit.py"))

    @patch.object(es, "_cleanroom_open", return_value=3)
    def test_unproven_counts_rules_without_controls(self, _audit):
        rep = es.build(ci=CI, controls={"a": "t.py"}, no_control={"b": "r", "c": "r"})
        # 2 条无负控规则 + V01/V02 两个「语义不可测」主张
        self.assertEqual(rep["counts"]["UNPROVEN"], 3)
        item = next(i for i in rep["items"] if i["id"] == "L02b")
        self.assertEqual(item["state"], "UNPROVEN")
        self.assertEqual(item["metric"]["current"], 2)   # 两条无负控规则
        cleanroom = next(i for i in rep["items"] if i["id"] == "L01")
        self.assertEqual(cleanroom["metric"]["current"], 3)

    @patch.object(es, "_cleanroom_open", return_value=3)
    def test_skipped_when_no_bpy(self, _audit):
        rep = es.build(ci=CI, bpy=False)
        item = next(i for i in rep["items"] if i["id"] == "L10")
        self.assertEqual(item["state"], "SKIPPED")

    @patch.object(es, "_cleanroom_open", return_value=3)
    def test_ratio_growth_vs_baseline_is_red(self, _audit):
        rep = es.build(ci=CI, controls={}, no_control={"b": "r"})
        v = es.violations(rep, base={"not_integrated": 0, "unproven": 0})
        self.assertTrue(any("NOT_INTEGRATED" in x or "未接入" in x for x in v) or v)
        ok = es.violations(rep, base={"not_integrated": rep["counts"]["NOT_INTEGRATED"],
                                      "unproven": rep["counts"]["UNPROVEN"]})
        self.assertEqual(ok, [])

    def test_live_ci_has_three_gates(self):
        rep = es.build()
        states = {i["id"]: i["state"] for i in rep["items"]}
        self.assertEqual(states["L01"], "EXECUTED")
        self.assertEqual(states["L02"], "EXECUTED")
        self.assertEqual(states["L03"], "EXECUTED")


if __name__ == "__main__":
    unittest.main()
