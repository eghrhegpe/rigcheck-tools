"""test_tool_count_source.py — 「工具计数」行内块的源必须钉在工具仓 HEAD（纯 stdlib）。

盯四件事（起因见 docgen._tool_counts 的 docstring，12-02 实测两个反例）：

1. **计数只认 HEAD**：别人工作区里未提交的脚本不许让主仓文档变红（假红），
   未跟踪的复现件（`.tmp_repro.py`）更不许被写成「入库」（假绿）。
2. **临时件口径含点前缀**：旧判据只认 `_` 前缀，`.tmp_*` 被算进总数且算成入库。
3. **没有 git 时退回盘上 glob**：工具仓单独 checkout / 无 git 环境，不许报错也不许报 0。
4. **`_tool_wip` 给差值**：HEAD ≠ 盘时报红文案要说明「差的是未提交件，不算文档的账」。

跑法：`python _rigcheck\\run.py selftest --only tool_count_source`
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import docgen      # noqa: E402


class Counting(unittest.TestCase):
    def setUp(self):
        self._orig = docgen._git_scripts

    def tearDown(self):
        docgen._git_scripts = self._orig

    def test_underscore_and_dot_prefix_are_temp(self):
        for s in ("_tmp_probe", ".tmp_repro", "_work_verify_x"):
            self.assertTrue(docgen._is_temp(s), s)
        for s in ("obj_peek", "uv_peek", "docs_meta"):
            self.assertFalse(docgen._is_temp(s), s)

    def test_counts_come_from_head_not_disk(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "_rigcheck").mkdir()
            docgen._git_scripts = lambda t: ["peek.py", "two.py", "_scratch.py",
                                             ".tmp_repro.py", "nested/deep.py"]
            total, tmp = docgen._tool_counts(root)
            self.assertEqual((total, tmp), (4, 2), "子目录件不该进根级计数")
            self.assertEqual(total - tmp, 2, "入库数 = 总数 − 临时数")

    def test_render_classifies_temp_after_head(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "_rigcheck").mkdir()
            docgen._git_scripts = lambda t: ["peek.py", ".tmp_repro.py"]
            self.assertEqual(docgen._render_tool_count(root, {}),
                             "2 个脚本 / 1 入库 + 1 临时",
                             "点前缀件再算入库 = 文档在骗读者")

    def test_falls_back_to_disk_glob_without_git(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tools = root / "_rigcheck"
            tools.mkdir()
            for n in ("peek.py", "_scratch.py", "notes.txt"):
                (tools / n).write_text("# x\n", encoding="utf-8")
            docgen._git_scripts = lambda t: None
            total, tmp = docgen._tool_counts(root)
            self.assertEqual((total, tmp), (2, 1), "无 git 时退回盘上 glob，别报 0")


class WipScope(unittest.TestCase):
    def setUp(self):
        self._orig = docgen._git_scripts

    def tearDown(self):
        docgen._git_scripts = self._orig

    def _tree(self, head):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        tools = root / "_rigcheck"
        tools.mkdir()
        (tools / "a.py").write_text("# a\n", encoding="utf-8")
        (tools / "b.py").write_text("# b\n", encoding="utf-8")   # 盘上多一个未跟踪件
        docgen._git_scripts = lambda t: list(head)
        return root

    def test_none_when_head_equals_disk(self):
        self.assertIsNone(docgen._tool_wip(self._tree(["a.py", "b.py"])),
                          "盘与 HEAD 同数 → 没有 WIP，报红文案不该加口径")

    def test_reports_head_and_disk_when_they_differ(self):
        self.assertEqual(docgen._tool_wip(self._tree(["a.py"])), (1, 2),
                         "差值 = 「未提交件不算文档的账」那条口径注的数据源")

    def test_none_without_git(self):
        root = self._tree(["a.py"])
        docgen._git_scripts = lambda t: None
        self.assertIsNone(docgen._tool_wip(root))


class RealTree(unittest.TestCase):
    def test_head_count_is_the_truth_not_disk_inflation(self):
        """真树回归：计数应当等于工具仓 HEAD 的根级 `.py`，不受盘上未跟踪件影响。"""
        root = HERE.parent                      # selftest 的 cwd = 主仓根
        tools = docgen._tools_dir(root)
        head = docgen._git_scripts(tools)
        if head is None:
            self.skipTest("工具仓不是 git 仓库（单独 checkout 的代码副本）")
        total, _tmp = docgen._tool_counts(root)
        self.assertEqual(total, len(docgen._root_py(head)))
        wip = docgen._tool_wip(root)
        disk = len([p for p in tools.glob("*.py") if p.name != "__init__.py"])
        if wip:
            self.assertEqual((wip[0], wip[1]), (total, disk),
                             "口径注必须说「HEAD 数 + 盘上数」，否则报红读成文档错")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio; ensure_utf8_stdio()   # GBK 控制台下 ✓⚠→ 抛 UnicodeEncodeError（docs/143 修复 #6）
    import os
    os.chdir(HERE.parent)
    unittest.main(verbosity=2)
