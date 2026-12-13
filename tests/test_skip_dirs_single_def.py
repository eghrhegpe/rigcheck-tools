# -*- coding: utf-8 -*-
"""SKIP_DIRS 只许定义一次（2026-12-13，从 shim-copies 恒绿事件反推出来）。

现场：`toollint.py` 里 `SKIP_DIRS` 有两处模块级赋值（112 行 / 3116 行），后者覆盖前者，
且后者含 `.work`。`check_shim_copies` 正是要走进 `.work` 找影子副本——它照 SKIP_DIRS 剪枝，
于是这条规则**永远 0 命中**，读数一直绿。判据没错，是共享常量被静默覆盖。

`check_def_drift` 只认 def/class，抓不到模块级赋值覆盖；本测试补这一格：
同一模块顶层对同一名字的赋值超过一次 = 后者静默生效，禁止。
"""
import ast
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))


class SkipDirsSingleDefinition(unittest.TestCase):

    def test_skip_dirs_assigned_once(self):
        tree = ast.parse((HERE / "toollint.py").read_text(encoding="utf-8"))
        hits = []
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                    getattr(t, "id", None) == "SKIP_DIRS" for t in node.targets):
                hits.append(node.lineno)
        self.assertEqual(len(hits), 1, f"SKIP_DIRS 顶层赋值 {len(hits)} 处：{hits}，后者会静默覆盖前者")

    def test_shim_scan_does_not_prune_dot_work(self):
        import toollint as TL
        # shim-copies 的剪枝集必须把 .work 排除在外，否则规则看不到影子副本
        skip = frozenset(TL.SKIP_DIRS) | {"rigcheck-assets", "rigcheck-dist", "rigcheck-binding"}
        self.assertNotIn(".work", skip)


if __name__ == "__main__":
    unittest.main()
