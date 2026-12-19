# -*- coding: utf-8 -*-
"""test_tool_index_lag.py — 「工具仓先走一步」不许把 CI 染红，但真漂移必须红。

背景（12-12 实测）：工具仓每次加一个根级 .py，主仓 016 的 auto:tool-index 就少一行；
两个仓由不同会话/不同时刻提交，于是 CI 第 15 步每 13 分钟红一次
（「磁盘 844 行 vs 现算 848 行」），唯一差别就是那几行新件。
闸门红成噪音 → 所有人 SKIP，这比漏判更贵。

放行条件收紧到一种：文档块里**每一行都在现算里、同名行内容完全一致**，只差新增。
任何一行内容不同、或文档里有盘上没有的工具，都还是真漂移，必须红。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import docgen  # noqa: E402

HEAD = """| 工具 | 形态 | 能力域 | 在用 | 用途（模块 docstring 首句） |
|---|---|---|---|---|
"""


def block(rows):
    body = "\n".join(rows)
    n = len(rows)
    return (HEAD + body + "\n"
            + f"| （共 {n} 个） | — | — | — | 本块由 `python _rigcheck/run.py table --write` 生成，手改即红 |\n")


A = "| `a.py` | cli | 其他 | 在用(3) | 甲 |"
B = "| `b.py` | lib | 治理 | 备用(1) | 乙 |"
C = "| `c.py` | blender | 绑权 | 新件(0) | 丙 |"


class ToolIndexLag(unittest.TestCase):
    def test_pure_addition_is_lag_not_drift(self):
        added = docgen._tool_index_only_grew(block([A, B]), block([A, B, C]))
        self.assertEqual(added, ["c.py"])

    def test_changed_row_is_drift(self):
        self.assertIsNone(
            docgen._tool_index_only_grew(block([A, B]), block([A, "| `b.py` | lib | 治理 | 在用(9) | 乙改 |", C])))

    def test_usage_count_change_is_not_drift(self):
        """「在用(N)」是现算引用数，不是文档口径：兄弟会话加一行 import 就变，不能判红。"""
        added = docgen._tool_index_only_grew(
            block([A, B]), block(["| `a.py` | cli | 其他 | 在用(31) | 甲 |", B, C]))
        self.assertEqual(added, ["c.py"])

    def test_removed_tool_is_drift(self):
        self.assertIsNone(docgen._tool_index_only_grew(block([A, B]), block([A])))

    def test_identical_is_not_reported(self):
        self.assertIsNone(docgen._tool_index_only_grew(block([A, B]), block([A, B])))

    def test_count_marker_difference_alone_is_lag(self):
        """「共 N 个」那行本身不参与比较——它跟着行数走，行数是结果不是判据。"""
        have = block([A, B]).replace("（共 2 个）", "（共 2 个）")
        want = block([A, B, C])
        self.assertEqual(docgen._tool_index_only_grew(have, want), ["c.py"])



class LegacyFooterSelfConsistency(unittest.TestCase):
    """冻结的历史快照（TOOL_CATALOG.txt 已接管索引、整块被跳过）里页脚与表体仍须自洽。"""

    def test_frozen_block_footer_mismatch_reported(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "_rigcheck").mkdir()
            (root / "docs").mkdir()
            (root / "_rigcheck" / "TOOL_CATALOG.txt").write_text("a.py\n", encoding="utf-8")
            raw = block([A, B]).replace("（共 2 个）", "（共 1 个）")
            text = ("# 016\n\n<!-- auto:tool-index -->\n" + raw + "<!-- /auto -->\n")
            (root / "docs" / "016-tool_index_test.md").write_text(text, encoding="utf-8")
            probs, _ = docgen.check(root, only=["tool-index"])
            self.assertEqual(len(probs), 1, probs)
            self.assertIn("页脚计数自相矛盾", probs[0])
            self.assertIn("页脚写 1，表体实际 2", probs[0])

if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)

class ToolFooterSelfConsistency(unittest.TestCase):
    def test_footer_count_mismatch_detected(self):
        """页脚计数必须等于表体行数；只差页脚也算文档自相矛盾（2026-12-17 实测 1074 行 vs 1071）。"""
        t = block([A, B])  # 2 行 + 页脚（共 2 个）
        self.assertIsNone(docgen._tool_footer_mismatch(t))
        bad = t.replace("（共 2 个）", "（共 1 个）")
        self.assertEqual(docgen._tool_footer_mismatch(bad), (1, 2))

    def test_no_footer_is_not_judged(self):
        self.assertIsNone(docgen._tool_footer_mismatch("| `a.py` | cli | 其他 | 在用(1) | 甲 |\n"))
