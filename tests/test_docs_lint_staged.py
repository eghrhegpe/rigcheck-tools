"""docslint --staged（D7-7b）的语义钉：只判本次 staged，存量不连坐。

为什么值得单测：这道闸的失败模式不是「判错」，而是「拦错人」——
把并行会话的存量红算到本次提交头上，人就会一律 SKIP_PRECOMMIT，闸等于没有。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.docs import docs_lint  # noqa: E402
from infrastructure.ci import precommit_paths  # noqa: E402

HEAD_OK = """# 001-ok

一句话：正常文档，头部齐全。
服役：证据
来源：本机测试
状态：临时

正文干净。
"""

BAD = """# 002-bad

一句话：坏引用文档。
服役：证据
来源：本机测试
状态：临时

引用裸编号 `999`，证据指向 `_rigcheck/reports/nope.json`。
"""


_GIT_LEAK = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_COMMON_DIR",
             "GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_COUNT",
             "GIT_NAMESPACE")


def _git(cwd, *args, env=None):
    # 2026-12-20：钩子里跑测试会继承 GIT_DIR/GIT_INDEX_FILE，临时仓的 commit 会写到真实仓 HEAD。
    clean = {k: v for k, v in (env or os.environ).items() if k not in _GIT_LEAK}
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
                   env=clean)


class StagedOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "docs" / "_archive").mkdir(parents=True)
        (self.tmp / "docs" / "_archive" / "INDEX.md").write_text(
            "| 文件 |\n| --- |\n| 001-ok.md |\n", encoding="utf-8")
        (self.tmp / "docs" / "001-ok.md").write_text(HEAD_OK, encoding="utf-8")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        _git(self.tmp, "init", "-q")
        _git(self.tmp, "add", "-A")
        _git(self.tmp, "commit", "-qm", "init", env=env)
        self.env = env

    def _staged(self):
        return docs_lint.lint_staged(self.tmp, docs_lint._staged_md(self.tmp))

    def test_unstaged_bad_file_is_not_judged(self):
        """坏文件只在工作树、没 add —— 不属于本次提交，不进判。"""
        (self.tmp / "docs" / "002-bad.md").write_text(BAD, encoding="utf-8")
        pr, _ = self._staged()
        self.assertEqual(docs_lint._staged_md(self.tmp), [])
        self.assertEqual(pr, [])

    def test_staged_bad_ref_blocks(self):
        (self.tmp / "docs" / "002-bad.md").write_text(BAD, encoding="utf-8")
        _git(self.tmp, "add", "docs/002-bad.md")
        pr, _ = self._staged()
        joined = "\n".join(pr)
        self.assertIn("`999`", joined)
        # 死证据不拦：430c577「死证据指针回体检口径（不判红）」——存量太多，判红等于拦所有人。
        # 存量清单归 dead_evidence_report.py，这里显式锁住这个决定，防止有人"顺手加回来"。
        self.assertNotIn("nope.json", joined)

    def test_new_doc_must_be_indexed(self):
        (self.tmp / "docs" / "003-new.md").write_text(HEAD_OK.replace("001-ok", "003-new"),
                                                      encoding="utf-8")
        _git(self.tmp, "add", "docs/003-new.md")
        pr, _ = self._staged()
        self.assertTrue(any("未收录" in p and "003-new.md" in p for p in pr), pr)

    def test_clean_new_doc_with_index_passes(self):
        (self.tmp / "docs" / "003-new.md").write_text(HEAD_OK.replace("001-ok", "003-new"),
                                                      encoding="utf-8")
        (self.tmp / "docs" / "_archive" / "INDEX.md").write_text(
            "| 文件 |\n| --- |\n| 001-ok.md |\n| 003-new.md |\n", encoding="utf-8")
        _git(self.tmp, "add", "docs/003-new.md", "docs/_archive/INDEX.md")
        pr, _ = self._staged()
        self.assertEqual(pr, [])

    def test_renamed_doc_checks_only_new_lines(self):
        # 2026-12-20：旧 --diff-filter=AM 漏掉重命名；改名并追加坏链接必须被抓住，
        # 但只改名、旧文里已有坏链接不应连坐。
        (self.tmp / "docs" / "006-stock.md").write_text(
            HEAD_OK.replace("001-ok", "006-stock") + "\n见 [旧坏](404-old.md)。\n",
            encoding="utf-8")
        _git(self.tmp, "add", "docs/006-stock.md")
        _git(self.tmp, "commit", "-qm", "stock doc", env=self.env)
        _git(self.tmp, "mv", "docs/006-stock.md", "docs/007-moved.md")
        (self.tmp / "docs" / "_archive" / "INDEX.md").write_text(
            "| 文件 |\n| --- |\n| 001-ok.md |\n| 007-moved.md |\n", encoding="utf-8")
        _git(self.tmp, "add", "-A")
        self.assertIn("docs/007-moved.md", docs_lint._staged_md(self.tmp))
        pr, _ = self._staged()
        self.assertEqual(pr, [], pr)
        with open(self.tmp / "docs" / "007-moved.md", "a", encoding="utf-8") as f:
            f.write("\n见 [新坏](405-new.md)。\n")
        _git(self.tmp, "add", "docs/007-moved.md")
        pr2, _ = self._staged()
        self.assertTrue(any("相对链接失效" in x and "405-new.md" in x for x in pr2), pr2)

    def test_renamed_document_checks_index_content_not_worktree(self):
        old = "docs/001-ok.md"
        new = "docs/007-moved.md"
        prefix = HEAD_OK + ("\n原有正文。\n" * 30)
        (self.tmp / old).write_text(prefix, encoding="utf-8")
        _git(self.tmp, "add", old)
        _git(self.tmp, "commit", "-qm", "long source for rename detection", env=self.env)
        _git(self.tmp, "mv", old, new)
        idx = "docs/_archive/INDEX.md"
        (self.tmp / idx).write_text("| 文件 |\n| --- |\n| 007-moved.md |\n",
                                    encoding="utf-8")
        _git(self.tmp, "add", idx)
        good = "\n见 [正常](../docs/_archive/INDEX.md)。\n"
        bad = "\n见 [损坏](404-worktree-mismatch.md)。\n"
        for staged, unstaged, should_block in ((bad, good, True), (good, bad, False)):
            with self.subTest(should_block=should_block):
                moved = self.tmp / new
                moved.write_text(prefix + staged, encoding="utf-8")
                _git(self.tmp, "add", new)
                moved.write_text(prefix + unstaged, encoding="utf-8")
                self.assertEqual(docs_lint._staged_path_map(self.tmp).get(new), old)
                problems, _ = self._staged()
                self.assertEqual(any("404-worktree-mismatch.md" in x for x in problems),
                                 should_block, problems)

    def test_staged_document_deleted_only_in_worktree_is_still_checked(self):
        rel = "docs/002-bad.md"
        p = self.tmp / rel
        p.write_text(BAD + "\n见 [坏链接](404-staged-only.md)。\n", encoding="utf-8")
        _git(self.tmp, "add", rel)
        p.unlink()
        self.assertIn(rel, docs_lint._staged_md(self.tmp))
        problems, _ = self._staged()
        self.assertTrue(any("相对链接失效" in x and "404-staged-only.md" in x
                            for x in problems), problems)

    def test_renamed_doc_must_be_reindexed(self):
        # 改名只判新增行，但新路径必须在 INDEX 里出现（否则原索引行变成旧名）。
        (self.tmp / "docs" / "006-stock.md").write_text(
            HEAD_OK.replace("001-ok", "006-stock"), encoding="utf-8")
        _git(self.tmp, "add", "docs/006-stock.md")
        _git(self.tmp, "commit", "-qm", "stock clean", env=self.env)
        _git(self.tmp, "mv", "docs/006-stock.md", "docs/008-moved.md")
        _git(self.tmp, "add", "-A")
        pr, _ = self._staged()
        self.assertTrue(any("未收录" in x and "008-moved.md" in x for x in pr), pr)

    def test_renamed_skill_existing_negative_not_reblocked(self):
        # 重命名 skill 不能被整份旧文连坐；只有新追加的禁令行才拦。
        dp = self.tmp / ".agents" / "skills" / "old"
        dp.mkdir(parents=True)
        skill = dp / "SKILL.md"
        skill.write_text("# skill\n\n禁止焊拓扑。\n", encoding="utf-8")
        _git(self.tmp, "add", str(skill.relative_to(self.tmp)))
        _git(self.tmp, "commit", "-qm", "old skill", env=self.env)
        newp = self.tmp / ".agents" / "skills" / "new"
        newp.mkdir(parents=True)
        _git(self.tmp, "mv", ".agents/skills/old/SKILL.md", ".agents/skills/new/SKILL.md")
        _git(self.tmp, "add", "-A")
        cached = precommit_paths.staged_paths(str(self.tmp))
        bad, msg = precommit_paths.skills_entry_gate(str(self.tmp), cached)
        self.assertFalse(bad, msg)
        moved = newp / "SKILL.md"
        with open(moved, "a", encoding="utf-8") as f:
            f.write("\n禁止改权重。\n")
        _git(self.tmp, "add", str(moved.relative_to(self.tmp)))
        cached = precommit_paths.staged_paths(str(self.tmp))
        bad2, msg2 = precommit_paths.skills_entry_gate(str(self.tmp), cached)
        self.assertTrue(bad2 and "禁止改权重" in msg2, msg2)

    def test_skill_md_staged_and_gate_targets(self):
        from infrastructure.ci import precommit_paths as P
        skill = self.tmp / ".agents" / "skills" / "demo" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("看 [坏](../../../docs/404-nope.md)。\n", encoding="utf-8")
        _git(self.tmp, "add", str(skill.relative_to(self.tmp)))
        self.assertIn(".agents/skills/demo/SKILL.md", docs_lint._staged_md(self.tmp))
        pr, _ = self._staged()
        self.assertTrue(any("相对链接失效" in x and "404-nope.md" in x for x in pr), pr)
        for pth in ("README.md", "ACTIVE.md", "REPO_MAP.md", "llms.txt",
                    ".agents/skills/demo/SKILL.md", "docs/001-ok.md"):
            self.assertTrue(P._is_doc_lint_target(pth), pth)
        self.assertFalse(P._is_doc_lint_target("notes.md"))

    def test_hook_gate_skips_non_docs(self):
        self.assertEqual(precommit_paths.docs_lint_gate(str(self.tmp), ["_rigcheck/run.py"]),
                         (False, ""))

    def test_toollint_gate_skips_main_repo_form(self):
        """主仓形态（仓根没有 toollint.py）必须自动跳过——别把「没装」读成「跑过绿了」。"""
        self.assertEqual(precommit_paths.toollint_gate(str(self.tmp), ["_rigcheck/run.py"]),
                         (False, ""))

    def test_toollint_gate_covers_non_root_py(self):
        """2026-12-20 全仓摸排后触发范围放宽到任一 .py（原口径只限根级/声明层）。"""
        (self.tmp / "toollint.py").write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        bad, _msg = precommit_paths.toollint_gate(str(self.tmp), ["sub/x.py"])
        self.assertTrue(bad, "非根级 .py 改动也应触发 toollint --fast")

    def test_edit_old_doc_does_not_inherit_stock_dead_pointer(self):
        """老文档里的存量死指针，不该拦「只改了别处一行」的提交。

        实测原型（2026-12-09）：docs/016 里有一条存量死证据指针，table --write 后一提交
        就被 7b 拦下——判据扫全文、不看本次新增行。修在改正文一行不该被那篇的旧账连坐。
        """
        (self.tmp / "docs" / "005-old.md").write_text(
            HEAD_OK.replace("001-ok", "005-old")
            + "\n证据见 `_rigcheck/reports/nope.json`（存量死指针）。\n", encoding="utf-8")
        _git(self.tmp, "add", "-A")
        _git(self.tmp, "commit", "-qm", "old with stock dead ptr", env=self.env)
        with open(self.tmp / "docs" / "005-old.md", "a", encoding="utf-8") as f:
            f.write("\n补一句与引用无关的正文。\n")
        _git(self.tmp, "add", "docs/005-old.md")
        pr, _ = self._staged()
        self.assertEqual(pr, [], f"存量死指针把本次一行改动连坐了：{pr}")

    def test_missing_headers_blocks(self):
        (self.tmp / "docs" / "004-bare.md").write_text("# 004-bare\n\n没头没脑。\n", encoding="utf-8")
        _git(self.tmp, "add", "docs/004-bare.md")
        pr, _ = self._staged()
        self.assertTrue(any("缺头部元数据" in p for p in pr), pr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
