# -*- coding: utf-8 -*-
"""test_shot_contract.py — 截图栈三条契约的负向测试（不渲图，纯 python）

覆盖：入口税（spec 非必填）、朝向必登记、朝向不二写、CAS 三元组不撞。
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import shot as S  # noqa: E402


class EntryTax(unittest.TestCase):
    def test_spec_not_required(self):
        ap = S.build_parser()
        acts = [x for p in ap._subparsers._group_actions[0].choices.values() for x in p._actions]
        required = [x.dest for x in acts if x.required]
        self.assertEqual(required, ["asset"])


class FrontAxis(unittest.TestCase):
    def test_registered(self):
        self.assertEqual(S.resolve_front_axis({"asset": "千恋万花-丛雨"}), "+Y")

    def test_unregistered_raises(self):
        with self.assertRaises(SystemExit):
            S.resolve_front_axis({"asset": "不存在-资产"})

    def test_conflict_raises(self):
        with self.assertRaises(SystemExit):
            S.resolve_front_axis({"asset": "千恋万花-丛雨", "front_axis": "-Y"})

    def test_every_spec_resolves(self):
        for s in S.specs():
            S.resolve_front_axis(s)


class EngineVer(unittest.TestCase):
    def test_triple_has_code_sha(self):
        sha = S.engine_sha()
        self.assertNotEqual(sha, "")
        self.assertLessEqual(len(sha), 20)


if __name__ == "__main__":
    unittest.main(verbosity=2)
