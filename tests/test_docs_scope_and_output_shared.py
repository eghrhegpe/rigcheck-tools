# -*- coding: utf-8 -*-
"""docs_scope / emit_report / run_root_write 共享出口回归。"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.cli import run_root_write  # noqa: E402
from core.docs_scope import corpus_files  # noqa: E402


def test_docs_scope_corpus_and_readme_flag():
    with tempfile.TemporaryDirectory() as td:
        r = Path(td)
        (r / "docs" / "_archive").mkdir(parents=True)
        (r / ".agents" / "skills" / "s").mkdir(parents=True)
        for p in ("docs/a.md", "docs/README.md", "docs/_archive/b.md",
                  ".agents/skills/s/x.md", "AGENTS.md", "README.md"):
            (r / p).write_text("x", encoding="utf-8")
        got = [p.relative_to(r).as_posix() for p in corpus_files(r)]
        assert "docs/_archive/b.md" not in got and "docs/README.md" in got, got
        got2 = [p.relative_to(r).as_posix() for p in corpus_files(r, skip_docs_readme=True)]
        assert "docs/README.md" not in got2 and "README.md" in got2, got2


def test_eye_emit_report_strict_and_normal():
    from eye import eye_island_probe as eip
    r = {"readings": [{"kind": "band", "name": "头", "picked_by": "x", "eye_band": [0, 1],
                       "parts_in_band": [{"name": "脸", "share": 1.0}]}],
         "findings": [{"level": "FAIL", "code": "EYE_PAINTED_NO_ISLAND", "msg": "m"}],
         "verdict": "EYE_PAINTED_NO_ISLAND"}
    with mock.patch("builtins.print"):
        assert eip.emit_report(r, "a.glb", strict=False) == 0
        assert eip.emit_report(r, "a.glb", strict=True) == 2


def test_run_root_write_argv_and_stdio():
    seen = {}

    def run(root, write):
        seen["root"], seen["write"] = str(root), write
        return 3

    with mock.patch("proc_io.ensure_utf8_stdio") as stdio:
        assert run_root_write(run, ["/tmp/asset", "--write"]) == 3
        assert seen == {"root": "/tmp/asset", "write": True}
        assert run_root_write(run, []) == 3
        assert seen == {"root": ".", "write": False}
        assert stdio.call_count == 2


CASES = [("文档语料范围与 README 开关", test_docs_scope_corpus_and_readme_flag),
         ("eyeprobe 报告输出与 strict 退出码", test_eye_emit_report_strict_and_normal),
         ("root+--write 主入口", test_run_root_write_argv_and_stdio)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("docs_scope/emit_report/run_root_write %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
