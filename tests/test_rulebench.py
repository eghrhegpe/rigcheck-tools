"""test_rulebench.py — 判据的尺子自己有负控吗（2026-12-12）。

rulebench 是"规则的规则"：它判每条 lint 规则有没有负控。它自己也会错——
如果 `uncovered_rules` 把没声明的规则放过去了，整个尺子就退化成一张好看的报表。
三例钉住：漏声明必须被点出、两条路（负控/冻结）任一成立即放行、空表不许被读成"全覆盖"。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.ci import rulebench  # noqa: E402


class RulebenchItself(unittest.TestCase):
    def test_rule_without_control_is_reported(self):
        self.assertEqual(rulebench.uncovered_rules(["a", "b"], {"a": "t.py"}, {}), ["b"])

    def test_frozen_rule_is_not_reported(self):
        self.assertEqual(rulebench.uncovered_rules(["a", "b"], {"a": "t.py"}, {"b": "待补"}), [])

    def test_declared_control_file_exists(self):
        missing = [p for p in rulebench.CONTROLS.values() if not (HERE / p).exists()]
        self.assertEqual(missing, [])

    def test_frozen_rules_still_exist(self):
        stale = [r for r in rulebench.NO_CONTROL if r not in rulebench.rules_from_source()]
        self.assertEqual(stale, [])

    def test_live_registry_is_fully_accounted(self):
        self.assertEqual(rulebench.uncovered_rules(rulebench.rules_from_source()), [])


if __name__ == "__main__":
    unittest.main()
