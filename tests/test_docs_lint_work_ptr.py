#!/usr/bin/env python
"""test_docs_lint_work_ptr.py — 现役文档 `.work/` 读数的现状快照（2026-12-08）。

`.work` 是会被清的临时区。证据类老文档里的指针死了是档案常态，闸不上；
但现役文档是要照着干活的口径，读数点不开 = 复核链断。当天实测 6 篇 10 条：
1003(4) / 713(2) / 1079 / 1116 / 1125 / 1129 各 1。

这里钉住四件事：
  ① 现役文档的死 `.work` 指针逐条报（带行号）；
  ② 服役=证据 的同一形态不报（scope 边界）；
  ③ 在盘、glob 命中、花括号列表、正文自陈 都不报（四种不猜）；
  ④ `_rigcheck/` 前缀与裸 `.work/` 一处同判。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.docs import docs_lint as L


def _hdr(serving: str) -> str:
    return ("# 1000-x\n\n"
            "> 一句话：测试文档\n"
            f"> 服役：{serving}\n"
            "> 来源：测试\n"
            "> 状态：测试\n\n")


class WorkPointerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docs" / "_archive").mkdir(parents=True)
        (self.root / "docs" / "README.md").write_text("# 索引\n", encoding="utf-8")
        (self.root / "docs" / "_archive" / "INDEX.md").write_text(
            "# 全量清单\n\n## 全量清单\n\n| 文档 | 是什么 | 服役 | 来源 | 状态 |\n|---|---|---|---|---|\n",
            encoding="utf-8")
        (self.root / "_rigcheck" / "reports").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _doc(self, name: str, body: str) -> None:
        (self.root / "docs" / name).write_text(body, encoding="utf-8")

    # ---- 纯函数层：四种「不猜」----

    def test_dead_pointer_reported_with_line(self):
        text = "前言\n\n读数落 `.work/x.json`\n"
        got = L.work_pointers_dead(self.root, text)
        self.assertEqual([(".work/x.json", 3)], got)

    def test_alive_pointer_silent(self):
        (self.root / "_rigcheck" / ".work" / "t").mkdir(parents=True)
        (self.root / "_rigcheck" / ".work" / "t" / "ok.json").write_text("{}", encoding="utf-8")
        text = "读数 `_rigcheck/.work/t/ok.json`\n"
        self.assertEqual([], L.work_pointers_dead(self.root, text))

    def test_bare_dot_work_resolves_repo_root(self):
        """裸 `.work/…` 指仓库根的按资产干活目录（只查 _rigcheck 会误杀活件）。"""
        (self.root / ".work" / "unicorn_bind_4k").mkdir(parents=True)
        (self.root / ".work" / "unicorn_bind_4k" / "parts.json").write_text("{}", encoding="utf-8")
        text = "`parts.json`：`.work/unicorn_bind_4k/parts.json`，含 hair_ids\n"
        self.assertEqual([], L.work_pointers_dead(self.root, text))

    def test_bare_dot_work_falls_back_to_tool_scratch(self):
        """裸写在工具仓 scratch 里的 `.work/…` 也认（两个根任一在盘即活）。"""
        (self.root / "_rigcheck" / ".work" / "t").mkdir(parents=True)
        (self.root / "_rigcheck" / ".work" / "t" / "s.json").write_text("{}", encoding="utf-8")
        text = "读数 `.work/t/s.json`\n"
        self.assertEqual([], L.work_pointers_dead(self.root, text))

    def test_glob_hit_is_alive(self):
        d = self.root / "_rigcheck" / ".work" / "shots" / "fit"
        d.mkdir(parents=True)
        (d / "a_armfit_front.png").write_bytes(b"x")
        text = "读数 `_rigcheck/.work/shots/fit/*_armfit_front.png`\n"
        self.assertEqual([], L.work_pointers_dead(self.root, text))

    def test_brace_list_is_not_a_path(self):
        text = "读数 `_rigcheck/.work/o_{rest,armY45}_armpit_iso.png`\n"
        self.assertEqual([], L.work_pointers_dead(self.root, text))

    def test_self_declared_line_silent(self):
        text = "读数 `.work/x.json` 已清理，结论按已转述读\n"
        self.assertEqual([], L.work_pointers_dead(self.root, text))

    # ---- 整条 lint 层：scope 只认现役 ----

    def _work_problems(self):
        problems, _infos = L.lint(self.root)
        return [p for p in problems if "现役文档的 `.work` 读数" in p]

    def test_active_doc_reports(self):
        self._doc("1000-a.md", _hdr("现役") + "读数 `.work/lost.json`\n")
        got = self._work_problems()
        self.assertEqual(1, len(got))
        self.assertIn("1000-a.md", got[0])
        self.assertIn(":8", got[0])          # 行号带出来
        self.assertIn(".work/lost.json", got[0])

    def test_evidence_doc_silent(self):
        self._doc("1001-b.md", _hdr("证据") + "读数 `.work/lost.json`\n")
        self.assertEqual([], self._work_problems())


if __name__ == "__main__":
    unittest.main(verbosity=2)
