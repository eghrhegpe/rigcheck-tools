# -*- coding: utf-8 -*-
"""git diff -U0 新增行号解析共享实现：docs_lint / toollint 共用。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.gitdiff import added_line_numbers  # noqa: E402

DIFF = """diff --git a/x.py b/x.py
--- a/x.py
+++ b/x.py
@@ -10,2 +10,3 @@ def f():
 old1
-old2
+new2
+new3
@@ -30 +31 @@
-old
+added
"""


def test_added_lines_multi_hunks_and_removed():
    got = added_line_numbers(DIFF)
    # hunk1: 上下文占 10，-old2 不推进，新增两行是 11/12；hunk2 新增 31
    assert got == {11, 12, 31}, got
    assert added_line_numbers("") == set()
    assert added_line_numbers("not a diff\n+hello") == set()


CASES = [("多 hunk 与删行不推进", test_added_lines_multi_hunks_and_removed)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("gitdiff 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
