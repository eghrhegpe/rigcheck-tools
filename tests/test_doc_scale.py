# -*- coding: utf-8 -*-
"""test_doc_scale.py — 文档规模预算棘轮的语义钉。

盯四件事：
1. 范围：docs/*.md（不含 _archive）+ skill references + 入口三件；其它 md 不进来；
2. 分类： docs 按头部 `服役：` 分现役/证据/归档/无头，skills 单列（没有服役头）；
3. 分层： 现役行数超过基线 → rc=1；总行数（技能/证据增补）超过基线只警告 → rc=0；
4. 换类： 总行数不变但把「证据」改成「现役」→ 现役预算越线，要红；
5. 跟踪： git 仓库里未跟踪的 WIP 文档不进基线。
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import doc_scale  # noqa: E402


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        _w(self.tmp / "docs" / "a.md", "# a\n\n> 服役：现役\n\n正文\n正文\n")
        _w(self.tmp / "docs" / "b.md", "# b\n\n> 服役：证据\n\n证据\n")
        _w(self.tmp / "docs" / "_archive" / "old.md", "旧案\n")
        _w(self.tmp / ".agents" / "skills" / "s" / "ref.md", "# ref\n内容\n")
        _w(self.tmp / "AGENTS.md", "# 红线\n")

    def test_scope_and_classes(self):
        s = doc_scale.scan(self.tmp)
        self.assertNotIn("docs/_archive/old.md", s)
        self.assertEqual(s["docs/a.md"]["cls"], "现役")
        self.assertEqual(s["docs/b.md"]["cls"], "证据")
        self.assertEqual(s[".agents/skills/s/ref.md"]["cls"], "skill")
        self.assertEqual(s["AGENTS.md"]["cls"], "无头")
        self.assertEqual(s["docs/a.md"]["lines"], 6)

    def test_totals(self):
        tot = doc_scale.totals(doc_scale.scan(self.tmp))
        self.assertEqual(tot["files"], 4)
        self.assertEqual(tot["total_lines"], 6 + 5 + 2 + 1)
        self.assertEqual(tot["active_lines"], 6)


class RatchetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.a = self.tmp / "docs" / "a.md"
        self.b = self.tmp / "docs" / "b.md"
        _w(self.a, "# a\n\n> 服役：现役\n\n正文\n")
        _w(self.b, "# b\n\n> 服役：证据\n\n证据\n")
        self._old = doc_scale.BASELINE_PATH
        doc_scale.BASELINE_PATH = self.tmp / "doc_scale_baseline.json"

    def tearDown(self):
        doc_scale.BASELINE_PATH = self._old

    def test_freeze_then_equal_passes(self):
        self.assertEqual(doc_scale.write_baseline(self.tmp), 0)
        self.assertEqual(doc_scale.report(self.tmp, check=True), 0)

    def test_active_growth_blocks(self):
        doc_scale.write_baseline(self.tmp)
        with self.a.open("a", encoding="utf-8") as f:
            f.write("多写一行\n")
        self.assertEqual(doc_scale.report(self.tmp, check=True), 1)

    def test_evidence_growth_warns_not_blocks(self):
        doc_scale.write_baseline(self.tmp)
        with self.b.open("a", encoding="utf-8") as f:
            f.write("证据增补\n")
        self.assertEqual(doc_scale.report(self.tmp, check=True), 0)

    def test_untracked_doc_ignored_in_git_repo(self):
        repo = Path(tempfile.mkdtemp())
        (repo / "docs").mkdir()
        tracked = "docs/正式 文档.md"
        _w(repo / tracked, "# a\n\n> 服役：现役\n")
        _w(repo / "docs" / "wip.md", "# wip\n" * 60)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        self.assertEqual(doc_scale.scan(repo), {})  # 空索引不能退回扫描全盘。
        subprocess.run(["git", "add", tracked], cwd=repo, check=True)
        s = doc_scale.scan(repo)
        self.assertIn(tracked, s)
        self.assertNotIn("docs/wip.md", s)

    def test_shrink_passes(self):
        doc_scale.write_baseline(self.tmp)
        self.a.write_text("# a\n\n> 服役：现役\n", encoding="utf-8")
        self.assertEqual(doc_scale.report(self.tmp, check=True), 0)

    def test_reclassify_evidence_to_active_blocks(self):
        doc_scale.write_baseline(self.tmp)
        self.b.write_text("# b\n\n> 服役：现役\n\n证据\n", encoding="utf-8")
        self.assertEqual(doc_scale.report(self.tmp, check=True), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)