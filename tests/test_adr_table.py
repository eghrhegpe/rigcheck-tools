"""test_adr_table.py — 决策索引表改生成块后的判据网（ADR-006 §待决 3，纯 stdlib）。

盯四件事：

1. **表里四列全部有源**：状态认 ADR 文件的「状态」行，一句话认 `| 一句话 |` 行（缺则回落 H1 标题），
   影响认 `| 影响 |` 行（缺则按 status 的 `pending_decisions` 派生点名件 / 全树级）。
2. **改 ADR 就等于改表**：把 ADR 的状态从「待拍板」改成「已定」，重渲染必须跟着变——
   这条是「一个事实只允许一处人工维护」的直接验证，也是本表改造的动机。
3. **缺「状态」行不许静默**：没有状态行的 ADR 必须在表里显式报缺，而不是渲染成空。
4. **塌缩防线覆盖本块**：`docs/decisions/ADR-*.md` 整批不在盘时，`block_guard` 要给拒写理由，
   否则一次误删就把 6 行决策索引洗成表头（docs/720 §七 同族）。

跑法：`python _rigcheck\\run.py selftest --only adr_table`
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import docgen      # noqa: E402
from paths_hash import REPO_ROOT             # noqa: E402  主仓根唯一来源（独立 worktree 下不再靠 tools 的父目录猜）

ADR_FULL = """# ADR-010 · 某条决策的标题

| 项 | 值 |
|---|---|
| 状态 | **待拍板**（2026-12-02 起挂起） |
| 一句话 | 带补充上下文的一句话（比 H1 更细） |
| 影响 | 全仓治理（人工写的口径） |
| 类别 | 测试 |

## 背景
正文。
"""

ADR_BARE = """# ADR-011 · 只有标题和状态的决策

| 项 | 值 |
|---|---|
| 状态 | **待拍板** |

## 背景
正文。
"""


def _tree(adrs: dict) -> tempfile.TemporaryDirectory:
    td = tempfile.TemporaryDirectory()
    dec = Path(td.name) / "docs" / "decisions"
    dec.mkdir(parents=True)
    for name, text in adrs.items():
        (dec / name).write_text(text, encoding="utf-8")
    return td


class Derived(unittest.TestCase):
    def test_all_four_columns_have_a_source(self):
        td = _tree({"ADR-010-x.md": ADR_FULL, "ADR-011-y.md": ADR_BARE})
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        truth = {"assets": [{"dir": "某资产", "pending_decisions": [{"adr": "ADR-011"}]}]}
        out = docgen._render_adr_table(root, truth)
        self.assertIn("待拍板（2026-12-02 起挂起）", out, "状态带括号上下文时不许被剪成两个字")
        self.assertIn("带补充上下文的一句话（比 H1 更细）", out)
        self.assertIn("全仓治理（人工写的口径）", out)
        # 无 一句话/影响 行的件：回落 H1 标题 + 派生点名件
        self.assertIn("只有标题和状态的决策", out)
        self.assertIn("点名 1 件：某资产", out)

    def test_pending_without_asset_says_tree_level(self):
        td = _tree({"ADR-011-y.md": ADR_BARE})
        self.addCleanup(td.cleanup)
        out = docgen._render_adr_table(Path(td.name), {"assets": []})
        self.assertIn("全树 / 治理级（不点名到件）", out)

    def test_editing_the_adr_moves_the_table(self):
        """改 ADR 的「状态」行 = 改表（本表不再存在第二处人工维护）。"""
        td = _tree({"ADR-011-y.md": ADR_BARE})
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        self.assertIn("待拍板", docgen._render_adr_table(root, {"assets": []}))
        (root / "docs" / "decisions" / "ADR-011-y.md").write_text(
            ADR_BARE.replace("**待拍板**", "**已定（2026-12-02）**"), encoding="utf-8")
        out = docgen._render_adr_table(root, {"assets": []})
        self.assertIn("已定（2026-12-02）", out)
        self.assertNotIn("| 待拍板 |", out)

    def test_missing_status_row_is_visible(self):
        td = _tree({"ADR-012-z.md": "# ADR-012 · 忘了写状态\n\n正文。\n"})
        self.addCleanup(td.cleanup)
        out = docgen._render_adr_table(Path(td.name), {"assets": []})
        self.assertIn("缺「状态」行", out)


class Guard(unittest.TestCase):
    def test_block_registered_with_a_source_glob(self):
        self.assertIn("adr-table", docgen.GENERATORS)
        # 12-12 起这张表的「影响」列要点名待拍板资产，真源里多了账本读数
        # （_rigcheck/reports/status.json）。契约不是「恰好一个 glob」，而是
        # 「ADR 目录必须挂上，且挂的每条都得是真源」——多挂一条不是放松。
        srcs = docgen.SOURCES.get("adr-table") or ()
        self.assertIn("docs/decisions/ADR-*.md", srcs,
                      "没挂真源 glob = block_guard 形同虚设（docs/213 同族教训）")
        self.assertTrue(all(isinstance(x, str) and x.strip() for x in srcs), srcs)

    def test_empty_decisions_dir_refuses_overwrite(self):
        td = _tree({"ADR-011-y.md": ADR_BARE})
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        have = "| ADR | 状态 | 一句话 | 影响 |\n|---|---|---|---|\n" + \
            "\n".join(f"| ADR-0{i} | 待拍板 | x | y |" for i in range(10, 16))
        want = "| ADR | 状态（派生） | 一句话 | 影响 |\n|---|---|---|---|"
        for f in (root / "docs" / "decisions").glob("*.md"):
            f.unlink()
        self.assertIn("真源整批不在盘", docgen.block_guard(root, "adr-table", have, want))


class RealTree(unittest.TestCase):
    def test_readme_block_covers_every_adr(self):
        root = REPO_ROOT             # 主仓根唯一来源（selftest 的 cwd = 主仓根）
        block = (root / "docs" / "decisions" / "README.md").read_text(encoding="utf-8")
        body = block.split("<!-- auto:adr-table -->", 1)[1].split("<!-- /auto", 1)[0]
        adrs = docgen.status_scan.load_adrs(root)
        self.assertTrue(adrs, "真实树上一条 ADR 都没读到")
        for a in adrs:
            self.assertIn(f"]({Path(a['file']).name})", body,
                          f"{a['adr']} 没出现在生成块里")
        self.assertNotIn("| ADR | 状态 | 一句话 | 影响 |", body,
                         "旧手写表头还在 = 块外仍有副本")

    def test_no_handwritten_table_outside_the_block(self):
        root = REPO_ROOT             # 主仓根唯一来源（selftest 的 cwd = 主仓根）
        text = (root / "docs" / "decisions" / "README.md").read_text(encoding="utf-8")
        body = text.split("<!-- auto:adr-table -->", 1)[1].split("<!-- /auto", 1)[0]
        outside = text.replace(body, "")
        self.assertNotIn("\n| [`ADR-", outside, "块外又手写了一行决策表")


class InlineMarkerTest(unittest.TestCase):
    """R38-F23 回归钉：行内块记号**带空格**也必须被解析。

    旧 INLINE_RE 只认 `<!--auto:X-->`；照块级写法写成 `<!-- auto:X -->…<!-- /auto -->`
    时，整块既不渲染也不触发「有记号没解析」护栏（护栏只认行首），table 静默判绿。
    """

    def test_spaced_inline_marker_parsed(self):
        text = "工具 <!-- auto:tool-count -->190<!-- /auto --> 个脚本"
        m = docgen.INLINE_RE.search(text)
        self.assertIsNotNone(m, "带空格的行内记号没被解析（R38-F23）")
        self.assertEqual(m.group("name"), "tool-count")

    def test_no_space_form_still_parsed(self):
        text = "工具 <!--auto:tool-count-->190<!--/auto--> 个"
        m = docgen.INLINE_RE.search(text)
        self.assertIsNotNone(m)
        self.assertEqual(m.group("name"), "tool-count")


class ToolCountScopeTest(unittest.TestCase):
    """脚本计数与 WIP 对照必须看到族目录，不能只数根级 10 件。"""

    def _tree(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        tools = root / "_rigcheck"
        (tools / "anim").mkdir(parents=True)
        (tools / "run.py").write_text("", encoding="utf-8")
        (tools / "anim" / "anim_x.py").write_text("", encoding="utf-8")
        return root

    def test_fallback_counts_family_scripts(self):
        root = self._tree()
        self.assertEqual(docgen._tool_counts(root), (2, 0))

    def test_tool_wip_uses_family_disk_count(self):
        root = self._tree()
        with mock.patch.object(docgen, "_git_scripts", return_value=["run.py", "anim_x.py"]):
            self.assertIsNone(docgen._tool_wip(root))


if __name__ == "__main__":
    import os
    os.chdir(HERE.parent)
    unittest.main(verbosity=2)
