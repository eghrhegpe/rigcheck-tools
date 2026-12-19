# -*- coding: utf-8 -*-
"""provenance 的负控：读数必须声明**它读的是哪棵树**。

事故形态（2026-12-13 连红三次）：
    本地 `rulebench --check-coverage` 报 30/46、`skip_audit` 报 OK，
    CI 却在同一处红。原因不是判据写错，是**那份改动从没进 HEAD**——
    共享 index 被并发 commit-tree 带走，`git diff --cached` 当时是绿的。
    同一个读数「65.2%」在工作树里和在提交树里长得一模一样。

所以账本工具在打印读数时必须附带来源：head blob 与 worktree blob 是否同一份。
    commit-backed  两侧同 blob → 这个读数可以被当作已入库
    worktree-differs / untracked / worktree-absent → 读数只在本机成立
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from diagnostics.probes import provenance as P  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], env=ENV,
                          capture_output=True, text=True)


def _repo(files: dict) -> Path:
    d = Path(tempfile.mkdtemp(prefix="prov_"))
    _git(d, "init", "-q")
    for name, text in files.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(text, encoding="utf-8")
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "-m", "base")
    return d


class States(unittest.TestCase):
    def test_commit_backed(self):
        d = _repo({"base.json": '{"v": 1}\n'})
        r = P.probe("base.json", root=d)
        self.assertEqual(r["state"], "commit-backed")
        self.assertEqual(r["verdict"], "ok")
        self.assertEqual(r["head_blob"], r["work_blob"])
        self.assertTrue(r["head_blob"])

    def test_worktree_differs(self):
        d = _repo({"base.json": '{"v": 1}\n'})
        (d / "base.json").write_text('{"v": 2}\n', encoding="utf-8")
        r = P.probe("base.json", root=d)
        self.assertEqual(r["state"], "worktree-differs")
        self.assertEqual(r["verdict"], "warn")
        self.assertNotEqual(r["head_blob"], r["work_blob"])

    def test_untracked_new_file(self):
        d = _repo({"base.json": "{}\n"})
        (d / "new.json").write_text("{}\n", encoding="utf-8")
        r = P.probe("new.json", root=d)
        self.assertEqual(r["state"], "untracked")
        self.assertEqual(r["verdict"], "warn")
        self.assertIsNone(r["head_blob"])

    def test_head_has_but_disk_deleted(self):
        d = _repo({"base.json": "{}\n"})
        (d / "base.json").unlink()
        r = P.probe("base.json", root=d)
        self.assertEqual(r["state"], "worktree-absent")
        self.assertEqual(r["verdict"], "warn")

    def test_absent_everywhere(self):
        d = _repo({"base.json": "{}\n"})
        r = P.probe("nope.json", root=d)
        self.assertEqual(r["state"], "absent")
        self.assertEqual(r["verdict"], "warn")

    def test_not_a_repo(self):
        d = Path(tempfile.mkdtemp(prefix="prov_"))
        (d / "x.json").write_text("{}\n", encoding="utf-8")
        r = P.probe("x.json", root=d)
        self.assertEqual(r["state"], "not-a-repo")
        self.assertEqual(r["verdict"], "unknown")


class StrictInCI(unittest.TestCase):
    """CI 里工作树必须等于检出的提交：不一致就不能算绿。本地改动合法，只 warn。"""

    def test_ci_blocks_worktree_only(self):
        self.assertEqual(P.strict_rc("worktree-differs", ci=True), 2)
        self.assertEqual(P.strict_rc("untracked", ci=True), 2)
        self.assertEqual(P.strict_rc("worktree-absent", ci=True), 2)

    def test_ci_allows_commit_backed(self):
        self.assertEqual(P.strict_rc("commit-backed", ci=True), 0)

    def test_local_never_blocks(self):
        for st in ("worktree-differs", "untracked", "absent"):
            self.assertEqual(P.strict_rc(st, ci=False), 0)

    def test_not_a_repo_is_unknown_not_fail(self):
        self.assertEqual(P.strict_rc("not-a-repo", ci=True), 0)


class CountSpec(unittest.TestCase):
    """`count(pathspec)` 是 toollint / docs_lint 共用的扫描面成分。"""

    def test_counts_py_only(self):
        d = _repo({"a.py": "x = 1\n", "b.md": "# x\n"})
        r = P.count(d, "*.py")
        self.assertTrue(r["ok"])
        self.assertEqual(r["tracked"], 1)
        self.assertEqual(r["untracked"], 0)
        self.assertEqual(r["dirty"], 0)

    def test_counts_untracked_and_dirty(self):
        d = _repo({"a.py": "x = 1\n"})
        (d / "new.py").write_text("y = 2\n", encoding="utf-8")
        (d / "a.py").write_text("x = 9\n", encoding="utf-8")
        r = P.count(d, "*.py")
        self.assertEqual(r["tracked"], 1)
        self.assertEqual(r["untracked"], 1)
        self.assertEqual(r["dirty"], 1)

    def test_pathspec_scopes(self):
        d = _repo({"a.py": "x = 1\n", "docs/x.md": "hi\n"})
        self.assertEqual(P.count(d, "docs/*.md")["tracked"], 1)
        self.assertEqual(P.count(d, "*.py")["tracked"], 1)     # 只有 a.py
        self.assertEqual(P.count(d, "docs/*.py")["tracked"], 0)

    def test_not_repo_degrades(self):
        d = Path(tempfile.mkdtemp(prefix="prov_"))
        self.assertFalse(P.count(d, "*.py")["ok"])

    def test_label_nonzero_says_uncommitted(self):
        d = _repo({"a.py": "x = 1\n"})
        (d / "new.py").write_text("y\n", encoding="utf-8")
        s = P.count_label(P.count(d, "*.py"), "py")
        self.assertIn("untracked 1", s)
        self.assertIn("未入库", s)


class Labels(unittest.TestCase):
    def test_ok_label_has_both_blobs(self):
        d = _repo({"base.json": "{}\n"})
        r = P.probe("base.json", root=d)
        s = P.label("base.json", r)
        self.assertIn("commit-backed", s)
        self.assertIn("head=", s)
        self.assertIn("work=", s)
        self.assertNotIn("还没进库", s)

    def test_warn_label_says_not_committed(self):
        d = _repo({"base.json": "{}\n"})
        (d / "base.json").write_text('{"min": 0.7}\n', encoding="utf-8")
        r = P.probe("base.json", root=d)
        self.assertIn("还没进库", P.label("base.json", r))

    def test_label_is_short(self):
        d = _repo({"base.json": "{}\n"})
        r = P.probe("base.json", root=d)
        # 短 sha：8 位，不是 40 位，且一行能放下
        self.assertEqual(len(r["head_blob"]), 8)
        self.assertLess(len(P.label("base.json", r)), 120)


if __name__ == "__main__":
    unittest.main(verbosity=2)
