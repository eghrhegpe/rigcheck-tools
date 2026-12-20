# -*- coding: utf-8 -*-
"""docgen 窄化跑不许为「资产账」买单（2026-12-15）。

背景：`check()` 原来无条件先 `_truth(root)` 扫全树（13 个资产、5 个 OBJ 三角面、
1.6 万次 iterdir，实测 9s），而提交期真正跑的 `--only tool-index,tool-count,tool-count-short`
三块一个资产字段都不读。改法是 `_LazyTruth` 惰性视图——`write()` 早就这么做了，`check()` 漏了。

两件事必须同时成立，缺一半就是假绿：
  · **窄化跑**：三块 tool-* 不读 truth → monkeypatch 成爆炸也不许被调用；
  · **全量跑**：`adr-table` 明确读 `truth["assets"]` → 必须真的读到，惰性视图没把账吃掉。

真仓直接跑（只读），不建临时树：这两块的口径就是「真仓的 1024 个脚本 / 13 个资产」。
"""
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from infrastructure.docs import docgen  # noqa: E402
from paths_hash import main_repo_root  # noqa: E402

ROOT = main_repo_root(HERE.parent)


@unittest.skipUnless((ROOT / "docs").is_dir(), "需主仓 docs/（独立 worktree checkout 无主仓 docs）")
class LazyTruthTest(unittest.TestCase):
    def setUp(self):
        self._real = docgen._truth
        self.calls = []

    def tearDown(self):
        docgen._truth = self._real

    def _explode(self, *a, **k):
        self.calls.append(1)
        raise AssertionError("窄化跑读了资产账")

    def test_tool_blocks_do_not_read_truth(self):
        docgen._truth = self._explode
        problems, infos = docgen.check(
            ROOT, only=["tool-index", "tool-count", "tool-count-short"])
        self.assertEqual(self.calls, [], "tool-* 三块不该触发 _truth")
        self.assertIsInstance(problems, list)
        self.assertIsInstance(infos, list)

    def test_adr_table_does_read_truth(self):
        seen = {}

        def _spy(root):
            seen["root"] = root
            return {"assets": []}

        docgen._truth = _spy
        docgen.check(ROOT, only=["adr-table"])
        self.assertIn("root", seen, "adr-table 读 assets，惰性视图必须真的去取账")


if __name__ == "__main__":
    unittest.main(verbosity=2)