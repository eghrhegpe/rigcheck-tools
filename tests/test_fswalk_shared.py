# -*- coding: utf-8 -*-
"""core.fswalk 目录剪枝扫描与 core.cli.root_write_parser 共享实现。"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.cli import root_write_parser  # noqa: E402
from core.fswalk import walk_md_files  # noqa: E402


def test_walk_md_skips_git_and_prunes():
    with tempfile.TemporaryDirectory() as td:
        r = Path(td)
        (r / "a.md").write_text("a", encoding="utf-8")
        (r / "skip").mkdir(); (r / "skip" / "b.md").write_text("b", encoding="utf-8")
        (r / ".git").mkdir(); (r / ".git" / "c.md").write_text("c", encoding="utf-8")
        (r / "sub").mkdir(); (r / "sub" / "d.md").write_text("d", encoding="utf-8")
        (r / "sub" / "x.txt").write_text("x", encoding="utf-8")
        (r / "venv").mkdir(); (r / "venv" / "pyvenv.cfg").write_text("", encoding="utf-8")
        (r / "venv" / "e.md").write_text("e", encoding="utf-8")
        got = [p.relative_to(r).as_posix() for p in walk_md_files(r, skip={"skip"})]
        assert got == ["a.md", "sub/d.md", "venv/e.md"], got
        got2 = [p.relative_to(r).as_posix() for p in walk_md_files(
            r, prune=lambda d, e, child: d == r and e.name == "venv" and (child / "pyvenv.cfg").is_file())]
        assert "venv/e.md" not in got2 and "a.md" in got2, got2


def test_root_write_parser():
    ap = root_write_parser("demo")
    a = ap.parse_args(["root-dir"])
    assert a.root == "root-dir" and a.write is False
    a = ap.parse_args(["root-dir", "--write"])
    assert a.write is True


CASES = [("目录剪枝与根级 prune", test_walk_md_skips_git_and_prunes),
         ("root + --write argparse", test_root_write_parser)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("fswalk/cli 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
