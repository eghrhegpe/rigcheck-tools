# -*- coding: utf-8 -*-
"""test_term_lint.py — 术语歧义 lint（017 / 1069）的语义钉。

盯五件事：
1. 正例必中：裸「岛」、裸 canonical（含中文紧邻）、裸「利用率」、旧写「UV 块」都命中；
2. 负例不误伤：UV 岛 / UV 岛（带空格）/ 孤岛 / 岛屿 / `canonical_facing` / 可疑块 / 反引号内示例 / 引号内引用；
3. 围栏代码块不判（JSON / 示例里的字符串不是叙述）；
4. `--staged` 只判本次 `+` 行，存量行不连坐（与 docs_lint --staged 同一纪律）；
5. 全量棘轮：超基线 = rc 1，低于基线 = 只提示「可下调」，持平 = 0。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.lint import term_lint  # noqa: E402


def _git(cwd, *args, env=None):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
                   env=env or os.environ)


class ScanLineTest(unittest.TestCase):
    def test_bare_island_hits(self):
        hits = term_lint.scan_line("这版有 12 岛，岛数偏多。")
        self.assertEqual([h["rule"] for h in hits], ["island", "island"])

    def test_qualified_island_passes(self):
        for line in ("UV 岛 12 个", "UV岛 12 个", "回到孤岛状态", "半岛 / 岛屿 / 群岛不算",
                     "写成「岛」是引用", "反引号里 `岛` 是举例"):
            self.assertEqual(term_lint.scan_line(line), [], line)

    def test_bare_canonical_hits(self):
        hits = term_lint.scan_line("该件非canonical，需转朝向。")
        self.assertEqual([h["rule"] for h in hits], ["canonical"])
        self.assertEqual(hits[0]["col"], 4)

    def test_identifiers_with_canonical_pass(self):
        for line in ("看 canonical_facing 字段", "facing_spec_ok 与 l_side 两个量",
                     "代码 `canonical` 不是叙述", "引号里的 “canonical” 是引用"):
            self.assertEqual(term_lint.scan_line(line), [], line)

    def test_pointer_alias_hits_and_canonical_name_passes(self):
        self.assertEqual([h["rule"] for h in term_lint.scan_line("拿指针件去跑探针。")],
                         ["pointer_alias"])
        for line in ("拿交付指针去跑探针。", "阶段指针写在说明.md。", "写成「指针件」是引用",
                     "代码 `指针件` 是旧字段名"):
            self.assertEqual(term_lint.scan_line(line), [], line)

    def test_bare_utilization_hits(self):
        hits = term_lint.scan_line("这版利用率 76%，利用率再高也不选。")
        self.assertEqual([h["rule"] for h in hits], ["utilization", "utilization"])

    def test_qualified_utilization_passes(self):
        for line in ("UV 利用率 76%", "UV利用率", "图集利用率 9.96%", "信息利用率账",
                     "xatlas 利用率 0.871", "xatlas 自报利用率", "面板 Utilization 75.4%",
                     "写成「利用率」是引用", "反引号里 `利用率` 是举例"):
            self.assertEqual(term_lint.scan_line(line), [], line)

    def test_uv_block_hits(self):
        hits = term_lint.scan_line("焊后 UV 块数 155，UV块也要写全。")
        self.assertEqual([h["rule"] for h in hits], ["uv_block", "uv_block"])

    def test_uv_block_passes(self):
        for line in ("UV 岛数 155", "UV岛 12 个", "可疑块 / 色块 / 代码块 / 连通块不算",
                     "写成「UV 块」是引用", "反引号里 `UV 块` 是旧写法"):
            self.assertEqual(term_lint.scan_line(line), [], line)

    def test_fenced_code_block_skipped(self):
        text = "正常。\n```json\n{\"name\": \"岛\"}\ncanonical\n```\n结束 UV 岛。\n"
        self.assertEqual([h for h in term_lint.scan_text(text)], [])

    def test_scan_text_reports_line_numbers(self):
        hits = term_lint.scan_text("第一行\n\n第三行有岛。\n第四行 bare canonical。\n")
        self.assertEqual([(h["line"], h["rule"]) for h in hits],
                         [(3, "island"), (4, "canonical")])


class StagedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "docs").mkdir()
        (self.tmp / "docs" / "001-old.md").write_text("旧文里有裸岛，这是存量。\n", encoding="utf-8")
        (self.tmp / "AGENTS.md").write_text("# 红线\n", encoding="utf-8")
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.env = env
        _git(self.tmp, "init", "-q")
        _git(self.tmp, "add", "-A")
        _git(self.tmp, "commit", "-qm", "init", env=env)

    def test_only_added_lines_judged(self):
        p = self.tmp / "docs" / "001-old.md"
        p.write_text("旧文里有裸岛，这是存量。\n新写的句子也有岛。\n", encoding="utf-8")
        _git(self.tmp, "add", "docs/001-old.md")
        hits = term_lint.scan_staged(self.tmp)
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0]["line"], 2)
        self.assertEqual(hits[0]["file"], "docs/001-old.md")

    def test_clean_new_line_passes(self):
        p = self.tmp / "docs" / "001-old.md"
        p.write_text("旧文里有裸岛，这是存量。\n新写的句子写 UV 岛。\n", encoding="utf-8")
        _git(self.tmp, "add", "docs/001-old.md")
        self.assertEqual(term_lint.scan_staged(self.tmp), [])

    def test_renamed_doc_judges_only_added_lines(self):
        # 2026-12-20：重命名文档不能被 --diff-filter=AM 漏掉；旧行存量不连坐。
        _git(self.tmp, "mv", "docs/001-old.md", "docs/002-moved.md")
        _git(self.tmp, "add", "-A")
        self.assertEqual(term_lint.scan_staged(self.tmp), [])
        with open(self.tmp / "docs" / "002-moved.md", "a", encoding="utf-8") as f:
            f.write("新写的句子也有岛。\n")
        _git(self.tmp, "add", "docs/002-moved.md")
        hits = term_lint.scan_staged(self.tmp)
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0]["file"], "docs/002-moved.md")
        self.assertEqual(hits[0]["line"], 2)

    def test_archive_and_unrelated_md_ignored(self):
        (self.tmp / "docs" / "_archive").mkdir()
        (self.tmp / "docs" / "_archive" / "x.md").write_text("旧案里的岛\n", encoding="utf-8")
        (self.tmp / "notes.md").write_text("临时笔记里的岛\n", encoding="utf-8")
        _git(self.tmp, "add", "docs/_archive/x.md", "notes.md")
        self.assertEqual(term_lint.scan_staged(self.tmp), [])


class RatchetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "docs").mkdir()
        self.doc = self.tmp / "docs" / "001-a.md"
        self.doc.write_text("有一个岛。\n", encoding="utf-8")
        self._old_baseline = term_lint.BASELINE_PATH
        term_lint.BASELINE_PATH = self.tmp / "_rigcheck" / "termlint_baseline.json"
        term_lint.BASELINE_PATH.parent.mkdir()

    def tearDown(self):
        term_lint.BASELINE_PATH = self._old_baseline

    def test_write_then_equal_passes(self):
        self.assertEqual(term_lint._write_baseline(self.tmp), 0)
        data = json.loads(term_lint.BASELINE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(data, {"docs/001-a.md": {"island": 1}})
        self.assertEqual(term_lint._check(self.tmp), 0)

    def test_increase_blocks(self):
        term_lint._write_baseline(self.tmp)
        self.doc.write_text("有一个岛。\n又多一个岛。\n", encoding="utf-8")
        self.assertEqual(term_lint._check(self.tmp), 1)

    def test_decrease_only_informs(self):
        term_lint._write_baseline(self.tmp)
        self.doc.write_text("改成 UV 岛了。\n", encoding="utf-8")
        self.assertEqual(term_lint._check(self.tmp), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)