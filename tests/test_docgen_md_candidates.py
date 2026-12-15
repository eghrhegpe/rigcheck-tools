# -*- coding: utf-8 -*-
"""`_md_candidates`（git grep 版兜底）必须与「全树读一遍再筛」等价。

背景：`table --check` 的兜底要在 661 篇 md 里找带 `auto:`/`fact:` 记号的文档，
实测 8s；换成 `git grep -l` 后只读 26 篇。**提速不能换来少检**，所以三条边界必须钉住：

  · 没有记号的文档不许进名单（否则白读，退回原样也没错，但会掩盖 grep 失效）；
  · **中文文件名**必须原样返回——`git` 默认把非 ASCII 路径 C-quote 成 `"docs/\\346..."`，
    2026-12-15 实测这一条会让 5 篇文档静默漏检（名单里是带引号的字面量，`Path` 不存在）；
  · **未跟踪的新文档**必须补进来（`git grep` 只看 index，刚写的文档看不见）。
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import docgen  # noqa: E402

SKIP = {"_rigcheck", ".git", ".work"}


def _git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True, env=env)


class MdCandidatesTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.email", "t@example.com")
        _git(self.repo, "config", "user.name", "t")
        d = self.repo / "docs"
        d.mkdir()
        (d / "has_marker.md").write_text("<!-- auto:tool-count -->\n", encoding="utf-8")
        (d / "plain.md").write_text("没有生成块\n", encoding="utf-8")
        (d / "中文-文档.md").write_text("<!-- fact:资产::tri -->\n", encoding="utf-8")
        (d / "nested").mkdir()
        (d / "nested" / "deep.md").write_text("<!-- auto:adr-table -->\n", encoding="utf-8")
        _git(self.repo, "add", "docs")
        _git(self.repo, "commit", "-q", "-m", "seed")
        # 未跟踪的新文档：git grep 看不见，必须由 ls-files -o 补
        (d / "fresh.md").write_text("<!-- auto:tool-index -->\n", encoding="utf-8")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.repo, ignore_errors=True)

    def test_matches_full_walk(self):
        got = {p.relative_to(self.repo).as_posix()
               for p in docgen._md_candidates(self.repo, SKIP)}
        self.assertEqual(got, {"docs/has_marker.md", "docs/中文-文档.md",
                               "docs/nested/deep.md", "docs/fresh.md"})

    def test_chinese_name_not_quoted(self):
        got = [p.relative_to(self.repo).as_posix()
               for p in docgen._md_candidates(self.repo, SKIP)]
        self.assertIn("docs/中文-文档.md", got)
        self.assertFalse([g for g in got if g.startswith('"')], "路径被 C-quote 了")


if __name__ == "__main__":
    unittest.main(verbosity=2)