# -*- coding: utf-8 -*-
"""拉伸判据的「变异存活」测试（2026-12-13，把一次性手工变异固化成可重放）

为什么固化：
    手工做 4 个变异（改坏判据 → 跑测试看红 → 恢复）只能证明「那一次」测试有杀伤力。
    判据后面还会被改；改完如果没人再变异一次，测试可能悄悄失去敏感度。
    本文件把 4 个变异做成常驻用例：复制模块 → 打坏 → 跑探针 → 必须观察到「行为偏离正确值」。

口径：
    · 变异后的行为**必须**与正确实现不同；相同即判该变异「存活」→ 测试本身失敏。
    · 探针只查一条代表性断言，不重跑 27 例（快，且失败信息清楚）。
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SRC = ROOT / "core" / "stretch_gate.py"

BASE_V2 = {
    "schema_version": "v2",
    "absolute_p95_mm": 11.34, "ratio_p95": 3.06, "over_threshold_edges": 24,
    "affected_span_mm": 30.0,
    "rest_sha": "r", "edge_set_sha": "e", "stat": "edge_p95", "unit": "mm", "sample": "edge",
}

# (名字, 要替换的原文, 替换成, 探针代码, 正确实现下探针该打印什么)
MUTANTS = [
    (
        "edges_worse 不看空间跨度",
        'and c["affected_span_mm"] >= b["affected_span_mm"]',
        'and True',
        # 双升 + 条数增但跨度缩：正确应 WARNING，删掉跨度条件就会升成 REGRESSION
        'r=SG.classify(b, c, CFG); print(r["verdict"])',
        "WARNING",
    ),
    (
        "comparability 不看 sample",
        'COMPARABILITY_KEYS = ("rest_sha", "edge_set_sha", "stat", "unit", "sample")',
        'COMPARABILITY_KEYS = ("rest_sha", "edge_set_sha", "stat", "unit")',
        'r=SG.classify(b, c, CFG); print(r["verdict"])',
        "INCOMPARABLE",
    ),
    (
        "MEASUREMENT_SENSITIVE 降成 WARNING",
        'verdict = "MEASUREMENT_SENSITIVE"',
        'verdict = "WARNING"',
        'r=SG.classify(b, c, CFG); print(r["verdict"])',
        "MEASUREMENT_SENSITIVE",
    ),
    (
        "v1 历史数据不再只读",
        'if v_b != SCHEMA_CURRENT or v_c != SCHEMA_CURRENT:',
        'if False:',
        'r=SG.classify(b, c, CFG); print(r["verdict"])',
        "LEGACY_READONLY",
    ),
]


def _case(which):
    if which == "span":
        b = BASE_V2
        c = {**BASE_V2, "ratio_p95": 3.40, "absolute_p95_mm": 12.10,
             "over_threshold_edges": 30, "affected_span_mm": 18.0}
    elif which == "sample":
        b = BASE_V2
        c = {**BASE_V2, "sample": "vertex"}
    elif which == "ratio_only":
        b = BASE_V2
        c = {**BASE_V2, "ratio_p95": 3.232, "absolute_p95_mm": 11.14}
    else:  # v1
        b = {k: v for k, v in BASE_V2.items() if k != "schema_version"}
        c = dict(b)
    return json.dumps(b, ensure_ascii=False), json.dumps(c, ensure_ascii=False)


CASES = {"edges_worse 不看空间跨度": "span", "comparability 不看 sample": "sample",
         "MEASUREMENT_SENSITIVE 降成 WARNING": "ratio_only", "v1 历史数据不再只读": "v1"}


class TestMutantsDie(unittest.TestCase):
    def test_each_mutant_changes_behavior(self):
        src = SRC.read_text(encoding="utf-8")
        for name, old, new, probe, want in MUTANTS:
            with self.subTest(mutant=name):
                self.assertIn(old, src, f"变异锚点失效（判据被改过？）：{name}")
                with tempfile.TemporaryDirectory() as td:
                    mod = Path(td) / "sg_mut.py"
                    mod.write_text(src.replace(old, new, 1), encoding="utf-8")
                    b, c = _case(CASES[name])
                    code = (
                        "import sys, json\n"
                        f"sys.path.insert(0, {td!r})\n"
                        "import sg_mut as SG\n"
                        "CFG={'abs_margin_mm':0.3,'ratio_margin':1.02}\n"
                        f"b=json.loads({b!r}); c=json.loads({c!r})\n"
                        + probe + "\n"
                    )
                    out = subprocess.run([sys.executable, "-c", code],
                                         capture_output=True, text=True)
                    self.assertEqual(out.returncode, 0, out.stderr[-400:])
                    got = out.stdout.strip().splitlines()[-1]
                    self.assertNotEqual(
                        got, want,
                        f"变异「{name}」存活：判据被改坏后行为仍是 {got}，说明这条断言不敏感")


if __name__ == "__main__":
    unittest.main(verbosity=2)
