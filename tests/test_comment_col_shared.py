# -*- coding: utf-8 -*-
"""comment_col 单一实现约束：comment_audit / comment_prune 不得再各抄一份。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.lint import comment_audit as ca  # noqa: E402
from infrastructure.lint import comment_prune as cp  # noqa: E402


def test_same_object_and_semantics():
    assert cp.comment_col is ca.comment_col
    cases = [
        ("", -1),
        ("plain code", -1),
        ("// header", 0),
        ("code(); // tail", 8),
        ('const u = "http://x"; // tail', 22),
        ("const s = '// not comment'; // real", 28),
        ("const s = `a // b`; // real", 20),
        ("const s = 'escape \\\\' // tail", 22),
        ('const s = "a \\\\" // tail', 17),
        ("a / b", -1),
        ("trailing //", 9),
        ("/", -1),
    ]
    for line, want in cases:
        assert ca.comment_col(line) == want, (line, ca.comment_col(line), want)


def test_audit_still_extracts_tail_comment():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "a.js"
        p.write_text('const u = "http://x"; // tail\n', encoding="utf-8")
        _, blocks = ca.comments_of(p)
        assert "// tail" in blocks, blocks


CASES = [("同一实现与字符串感知", test_same_object_and_semantics),
         ("audit 行尾注释仍可抽", test_audit_still_extracts_tail_comment)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("comment_col 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
