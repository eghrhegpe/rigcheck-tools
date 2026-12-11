# -*- coding: utf-8 -*-
"""test_no_dup_tool_count.py — 活文档不再重复维护「工具数」。

2026-12-12 起因：README / docs/README / 016 头部各写一份「共 N 个」，
而工具仓每加一件根级脚本，三处就同时过期——CI 第 15 步因此在两小时内红了 4 次
（821→822→823→824→827，每次都是同一句话）。真源只有一处：016 文末那张表
（由 `run.py table --write` 从 git HEAD 生成）。其余地方的 N 是它的手抄副本。

这条钉两件事：
  1. 活文档里不许再出现 `auto:tool-count` 记号（不许把副本加回来）；
  2. 表格本身可以变，但必须由生成器写——出现记号就说明有人在手工同步。
"""
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent.parent   # 主仓根（tests/ 在 _rigcheck 下）
MARK = re.compile(r"auto:tool-count")
# 允许出现的地方：生成器本体、测试自身、历史档案（gen-* 与 .work）——它们在记录过去，
# 不是现役声明；现役只有 README / docs/README / 016。
LIVE = ("README.md", "docs/README.md", "docs/016-tool_index_2026-11-29.md")


class NoDupToolCount(unittest.TestCase):
    def test_live_docs_have_no_count_marker(self):
        for rel in LIVE:
            p = HERE / rel
            if not p.exists():          # 主仓布局里才查；工具仓单独 checkout 时跳过
                continue
            hits = [i + 1 for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines())
                    if MARK.search(ln)]
            self.assertEqual([], hits, f"{rel} 又写回了工具数副本（行 {hits}）——真源在 016 表内")

    def test_index_table_still_has_footer(self):
        """索引表还在（防止有人为了消红把整块删掉）。"""
        p = HERE / "docs/016-tool_index_2026-11-29.md"
        if not p.exists():
            self.skipTest("工具仓布局：没有 016")
        text = p.read_text(encoding="utf-8")
        self.assertIn("auto:tool-index", text)
        self.assertIn("由 `python _rigcheck", text)


if __name__ == "__main__":
    unittest.main()
