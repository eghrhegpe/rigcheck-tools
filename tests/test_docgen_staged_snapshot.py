"""提交期 `table --staged`：新文档与 INDEX 同提交不再死锁（12-19 实测）。

旧链路的矛盾：
  · docs_lint --staged 要求 INDEX（工作树）里已有新文档行；
  · table --check 的 docs-index 却从 HEAD 读文档名单 → 无论怎么改都判 INDEX 过期。
根治是两者都看 git index 暂存快照：把新文档先 add，再 `table --write --staged`，
把生成的 INDEX add，两个闸就能在同一暂存状态一起通过。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.docs import docgen  # noqa: E402
from infrastructure.docs import docs_lint  # noqa: E402
from infrastructure.ci import precommit_paths  # noqa: E402

DOC_TMPL = """# {name}

一句话：测试文档，头部齐全。
服役：证据
来源：本机测试
状态：临时

正文干净。
"""

INDEX_INIT = """# INDEX

<!-- auto:docs-index -->
<!-- /auto -->
"""


def _git(cwd, *args, env=None):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
                   env=env or os.environ)


class StagedDocsIndex(unittest.TestCase):
    def setUp(self):
        for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
            os.environ.pop(k, None)
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "docs" / "_archive").mkdir(parents=True)
        (self.tmp / "docs" / "001-ok.md").write_text(DOC_TMPL.format(name="001-ok"), encoding="utf-8")
        (self.tmp / "docs" / "_archive" / "INDEX.md").write_text(INDEX_INIT, encoding="utf-8")
        self.env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        _git(self.tmp, "init", "-q")
        _git(self.tmp, "add", "-A")
        # 首版 INDEX 由磁盘文档生成（此时还没有 HEAD 可读）
        self.assertEqual(docgen.write(self.tmp, only=["docs-index"])[1], [])
        _git(self.tmp, "add", "docs/_archive/INDEX.md")
        _git(self.tmp, "commit", "-qm", "init", env=self.env)

    def _add_doc(self, name):
        (self.tmp / "docs" / name).write_text(DOC_TMPL.format(name=name), encoding="utf-8")
        _git(self.tmp, "add", f"docs/{name}")

    def test_staged_check_sees_staged_new_doc_and_passes_after_write(self):
        self._add_doc("002-new.md")
        # 暂存区有 002，暂存区 INDEX 还没有 → staged 检查应判过期（而不是看不见新文档）
        probs, _ = docgen.check(self.tmp, only=["docs-index"], staged=True)
        self.assertTrue(any("docs-index" in p and "过期" in p for p in probs), probs)

        # 按暂存快照重写 INDEX（能看到 002），再 add INDEX
        changed, skipped = docgen.write(self.tmp, only=["docs-index"], staged=True)
        self.assertEqual((changed, skipped), (1, []))
        idx_text = (self.tmp / "docs" / "_archive" / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("002-new.md", idx_text)
        _git(self.tmp, "add", "docs/_archive/INDEX.md")

        # 同一暂存状态：生成块闸 + docs_lint 闸 + 新文档收录闸 全绿
        probs, _ = docgen.check(self.tmp, only=["docs-index"], staged=True)
        self.assertEqual(probs, [])
        lint_probs, _ = docs_lint.lint_staged(self.tmp, docs_lint._staged_md(self.tmp))
        self.assertEqual(lint_probs, [])
        self.assertEqual(precommit_paths.docs_lint_gate(
            str(self.tmp), ["docs/002-new.md", "docs/_archive/INDEX.md"]), (False, ""))

        # 老口径（读 HEAD）仍会判过期：证明以前「两遍陷阱」的根因确实在这里
        old_probs, _ = docgen.check(self.tmp, only=["docs-index"])
        self.assertTrue(any("docs-index" in p for p in old_probs), old_probs)

    def test_staged_index_ignores_unstaged_draft(self):
        self._add_doc("002-new.md")
        (self.tmp / "docs" / "003-draft.md").write_text(DOC_TMPL.format(name="003-draft"), encoding="utf-8")
        docgen.write(self.tmp, only=["docs-index"], staged=True)
        idx_text = (self.tmp / "docs" / "_archive" / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("002-new.md", idx_text)
        self.assertNotIn("003-draft.md", idx_text)

    def test_docs_lint_reads_staged_index_not_worktree(self):
        """INDEX 只改了工作树没暂存 → 不能算「已收录」，否则提交进去的树仍缺行。"""
        self._add_doc("003-new.md")
        idx_p = self.tmp / "docs" / "_archive" / "INDEX.md"
        idx_p.write_text(idx_p.read_text(encoding="utf-8") + "\n| 003-new.md |\n", encoding="utf-8")
        probs, _ = docs_lint.lint_staged(self.tmp, docs_lint._staged_md(self.tmp))
        self.assertTrue(any("未收录" in p and "003-new.md" in p for p in probs), probs)

    def test_hook_docs_block_check_uses_staged_snapshot(self):
        """pre-commit 的生成块闸必须传 --staged，否则仍按 HEAD 判过期。"""
        (self.tmp / "_rigcheck").mkdir(exist_ok=True)
        (self.tmp / "_rigcheck" / "run.py").write_text("", encoding="utf-8")
        fake = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(precommit_paths, "run_capture", return_value=fake) as rc:
            bad, out = precommit_paths.docs_block_stale(
                str(self.tmp), ["docs/002-new.md", "docs/_archive/INDEX.md"])
        self.assertEqual((bad, out), (False, ""))
        args = rc.call_args[0][0]
        self.assertIn("--staged", args)
        self.assertEqual(args[-1], "--staged")

        with mock.patch.object(precommit_paths, "run_capture", return_value=fake) as rc:
            precommit_paths.docs_block_stale(str(self.tmp), ["_rigcheck/bind_flow.py"])
        args = rc.call_args[0][0]
        self.assertIn("--staged", args)
        self.assertIn("tool-index,tool-count,tool-count-short", args)


if __name__ == "__main__":
    unittest.main(verbosity=2)
