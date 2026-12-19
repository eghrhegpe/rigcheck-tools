"""test_docs_lint_naming.py — docs 命名规范的现状快照（2026-12-08，编号段封盘后）。

盯四件事：

1. **旧编号仍放行**：三位（`105-x.md`）与四位（`1018-x.md`）都不提醒。
2. **日期命名放行**：`2026-12-08-<topic>.md` 不提醒——这是 ACTIVE §四 的新口径。
3. **半成品要提醒**：`2026-12-08.md`（像日期但没 topic）不算合规。它会被 `^\\d{3,4}-`
   顺手放过（"2026-" 像四位编号），所以判断顺序必须在测试里锁死。
4. **真的没名字才提醒**：`notes.md` 报「命名不合规」。

为什么要有这条：2026-12-08 实测 docs_lint 150 条提醒里 147 条是这条规则对
日期命名与 1000 段四位数误报——真提醒（死指针 2、点名 120 篇、一句话超长 53）被噪声埋掉。
修规则容易，但没有快照就会在下次「顺手改回三位」时静默复发。

跑法：`python _rigcheck\\test_docs_lint_naming.py`
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import docs_lint      # noqa: E402


class NameCompliesTest(unittest.TestCase):
    def test_three_digit_numbered(self):
        self.assertTrue(docs_lint.name_complies("105-relink_chain.md"))

    def test_four_digit_numbered(self):
        self.assertTrue(docs_lint.name_complies("1018-拆分形态门禁_2026-12-05.md"))
        self.assertTrue(docs_lint.name_complies("1160-hair_a3_shell_and_head_reroot_2026-12-08.md"))

    def test_dated_with_topic(self):
        self.assertTrue(docs_lint.name_complies("2026-12-08-plan_status.md"))

    def test_date_without_topic_rejected(self):
        self.assertFalse(docs_lint.name_complies("2026-12-08.md"))

    def test_bare_name_rejected(self):
        self.assertFalse(docs_lint.name_complies("notes.md"))
        self.assertFalse(docs_lint.name_complies("plan_status.md"))

    def test_non_padded_date_rejected(self):
        self.assertFalse(docs_lint.name_complies("2026-1-8-plan.md"))

    def test_readme_has_no_special_case_here(self):
        """README 的豁免在调用方（lint 里 skip），不在纯函数里——锁住这条边界。"""
        self.assertFalse(docs_lint.name_complies("README.md"))

    def test_num_prefix_ignores_dates(self):
        """`2026-12-08-x.md` 不是编号 2026——撞号检查与编号索引共用这一份定义。"""
        self.assertIsNone(docs_lint.num_prefix("2026-12-08-w0_final.md"))
        self.assertIsNone(docs_lint.num_prefix("2026-12-08-motion_smoke_fingerprint.md"))
        self.assertEqual("105", docs_lint.num_prefix("105-legacy.md"))
        self.assertEqual("1018", docs_lint.num_prefix("1018-four.md"))
        self.assertIsNone(docs_lint.num_prefix("notes.md"))


class LintIntegrationTest(unittest.TestCase):
    """整条 lint 跑一遍：只数「命名不合规」这一类提醒，别受其它层干扰。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        (root / "docs" / "_archive").mkdir(parents=True)
        (root / "docs" / "README.md").write_text("# 索引\n", encoding="utf-8")
        (root / "docs" / "_archive" / "INDEX.md").write_text(
            "# 全量清单\n\n## 全量清单\n\n| 文档 | 是什么 | 服役 | 来源 | 状态 |\n|---|---|---|---|---|\n",
            encoding="utf-8")
        self.root = root

    def tearDown(self):
        self._tmp.cleanup()

    def _naming_infos(self):
        _problems, infos = docs_lint.lint(self.root)
        return [i for i in infos if "命名不合规" in i]

    def test_compliant_names_are_silent(self):
        for name in ("105-legacy.md", "1018-four.md", "2026-12-08-topic.md"):
            (self.root / "docs" / name).write_text("# x\n", encoding="utf-8")
        self.assertEqual([], self._naming_infos())

    def test_incompliant_name_reported_once(self):
        (self.root / "docs" / "notes.md").write_text("# x\n", encoding="utf-8")
        got = self._naming_infos()
        self.assertEqual(1, len(got))
        self.assertIn("notes.md", got[0])
        self.assertIn("YYYY-MM-DD", got[0])

    def test_readme_not_reported(self):
        self.assertEqual([], self._naming_infos())

    def test_two_dated_names_do_not_collide(self):
        """同两篇日期命名不许被读成「编号 2026 撞号」——这是日期口径落地时踩过的假红。"""
        for name in ("2026-12-08-a.md", "2026-12-08-b.md"):
            (self.root / "docs" / name).write_text("# x\n", encoding="utf-8")
        problems, _infos = docs_lint.lint(self.root)
        self.assertEqual([], [p for p in problems if "撞成" in p])


if __name__ == "__main__":
    unittest.main(verbosity=2)
