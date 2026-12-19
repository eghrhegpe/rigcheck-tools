# -*- coding: utf-8 -*-
"""docs_lint ⑧ Markdown 相对链接检查的回归。

背景：归档搬家后 11 条真死链零检出（旧判据只扫裸路径证据指针）。闸门口径：
  - 现役层根入口（AGENTS/ACTIVE/README/REPO_MAP/llms.txt）+ docs/（不含 _archive/）
    + .agents/skills/ 的本地相对链接必须点得开；
  - http(s)/mailto/# 锚点、裸标识（BV 号等既无 . 也无 /）跳过；
  - 围栏代码块里的示例链接不算；lint_staged 只判本次新增行。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.docs import docs_lint  # noqa: E402


class MdLinks(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "docs" / "_archive").mkdir(parents=True)
        (self.root / ".agents" / "skills" / "x").mkdir(parents=True)

    def _w(self, rel, text):
        p = self.root / rel
        p.write_text(text, encoding="utf-8")
        return p

    def test_dead_relative_link_flagged(self):
        p = self._w("docs/001-a.md", "看 [旧文](700-old.md)。\n")
        out = docs_lint._md_link_problems(self.root, p)
        self.assertEqual(len(out), 1)
        self.assertIn("相对链接失效", out[0])
        self.assertIn("docs/001-a.md:1", out[0])

    def test_archive_target_ok(self):
        self._w("docs/_archive/700-old.md", "x\n")
        p = self._w("docs/001-a.md", "看 [旧文](_archive/700-old.md)。\n")
        self.assertEqual(docs_lint._md_link_problems(self.root, p), [])

    def test_non_file_targets_ignored(self):
        p = self._w(
            "docs/001-a.md",
            "[a](https://example.com/x) [b](mailto:x@y) [c](#sec) [d](BV1eisB6bEwb)\n")
        self.assertEqual(docs_lint._md_link_problems(self.root, p), [])

    def test_fenced_code_ignored(self):
        p = self._w("docs/001-a.md", "```\n[x](nope.md)\n```\n外链 [y](nope2.md)\n")
        out = docs_lint._md_link_problems(self.root, p)
        self.assertEqual(len(out), 1)
        self.assertIn("nope2.md", out[0])

    def test_only_lines_filter(self):
        p = self._w("docs/001-a.md", "ok\n\n[x](nope.md)\n")
        self.assertEqual(docs_lint._md_link_problems(self.root, p, only_lines={1}), [])
        self.assertEqual(len(docs_lint._md_link_problems(self.root, p, only_lines={3})), 1)

    def test_skills_scanned_and_archive_excluded(self):
        self._w("docs/_archive/old.md", "[x](nope.md)\n")
        sp = self._w(".agents/skills/x/SKILL.md", "[x](../../../docs/nope.md)\n")
        files = [f.relative_to(self.root).as_posix() for f in docs_lint._active_md_files(self.root)]
        self.assertIn(".agents/skills/x/SKILL.md", files)
        self.assertNotIn("docs/_archive/old.md", files)
        out = docs_lint._md_link_problems(self.root, sp)
        self.assertEqual(len(out), 1)
        self.assertIn("SKILL.md:1", out[0])

    def test_root_entry_files_scanned(self):
        """根入口（README.md / llms.txt 等）也属于现役层，死链不能被漏掉。"""
        self._w("README.md", "看 [旧文](docs/700-old.md)。\n")
        self._w("llms.txt", "看 [模块](_rigcheck/core/nope.py)。\n")
        self._w("docs/_archive/700-old.md", "x\n")
        rels = [f.relative_to(self.root).as_posix() for f in docs_lint._active_md_files(self.root)]
        self.assertIn("README.md", rels)
        self.assertIn("llms.txt", rels)
        probs = docs_lint._md_link_problems(self.root, self.root / "README.md")
        self.assertEqual(len(probs), 1)
        self.assertIn("README.md:1", probs[0])
        probs2 = docs_lint._md_link_problems(self.root, self.root / "llms.txt")
        self.assertEqual(len(probs2), 1)
        self.assertIn("llms.txt:1", probs2[0])

    def test_lint_staged_new_file(self):
        repo = self.root
        (repo / "docs" / "_archive" / "INDEX.md").write_text(
            "| 文件 |\n| --- |\n| 001-ok.md |\n", encoding="utf-8")
        (repo / "docs" / "001-ok.md").write_text(
            "# 001-ok\n\n摘要：正常。\n服役：证据\n来源：本机测试\n状态：临时\n\n正文。\n",
            encoding="utf-8")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=str(repo), check=True,
                       capture_output=True, env=env)
        (repo / "docs" / "002-bad.md").write_text(
            "# 002-bad\n\n摘要：坏链接。\n服役：证据\n来源：本机测试\n状态：临时\n\n"
            "见 [缺](404-nope.md)。\n", encoding="utf-8")
        (repo / "docs" / "_archive" / "INDEX.md").write_text(
            "| 文件 |\n| --- |\n| 001-ok.md |\n| 002-bad.md |\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        rels = docs_lint._staged_md(repo)
        problems, _ = docs_lint.lint_staged(repo, rels)
        self.assertTrue(any("相对链接失效" in p and "404-nope.md" in p for p in problems), problems)


    def test_lint_staged_root_entry(self):
        repo = Path(tempfile.mkdtemp())
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        (repo / "README.md").write_text("# r\n[ok](README.md)\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=str(repo), check=True, capture_output=True, env=env)
        (repo / "README.md").write_text("# r\n[ok](README.md)\n[坏](docs/nope.md)\n", encoding="utf-8")
        (repo / "llms.txt").write_text("看 [坏模块](_rigcheck/core/nope.py)\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True, capture_output=True)
        rels = docs_lint._staged_md(repo)
        self.assertIn("README.md", rels)
        self.assertIn("llms.txt", rels)
        problems, _ = docs_lint.lint_staged(repo, rels)
        self.assertTrue(any("README.md:3" in p and "docs/nope.md" in p for p in problems), problems)
        self.assertTrue(any("llms.txt:1" in p and "nope.py" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()