# -*- coding: utf-8 -*-
"""账本本身也要有判据：能数出来、能拦住新增、减少后基线可对齐。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.reports import criteria_audit as A  # noqa: E402


def _mk(root: Path, name: str, body: str) -> None:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")


class ContentFromHead(unittest.TestCase):
    """内容也取自 HEAD：本地删了/改了工作树，账本仍按提交算（CI 与本地同源）。"""

    def test_worktree_deletion_does_not_shrink_scan(self):
        import subprocess, tempfile
        from infrastructure.reports import criteria_audit as CA
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=r, check=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=r, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=r, check=True)
            (r / "pkg").mkdir()
            (r / "pkg/a.py").write_text("def f(x):\n    if x > 0.5:\n        return 'FAIL'\n",
                                    encoding="utf-8")
            subprocess.run(["git", "add", "pkg/a.py"], cwd=r, check=True)
            subprocess.run(["git", "commit", "-qm", "c1"], cwd=r, check=True)
            (r / "pkg/a.py").unlink()                      # 工作树里删掉（未提交）
            cur = CA.scan(r)
            self.assertEqual(cur["files"].get("pkg/a.py"), [2])


class TrackedUsesHead(unittest.TestCase):
    """_tracked 只认 HEAD：暂存的重命名不能改变基线口径（2026-12-12 事故）。"""

    def test_staged_rename_is_not_counted(self):
        import subprocess, tempfile
        from infrastructure.reports import criteria_audit as CA
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=r, check=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=r, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=r, check=True)
            (r / "a.py").write_text("x=1\n", encoding="utf-8")
            subprocess.run(["git", "add", "a.py"], cwd=r, check=True)
            subprocess.run(["git", "commit", "-qm", "c1"], cwd=r, check=True)
            (r / "sub").mkdir()
            subprocess.run(["git", "mv", "a.py", "sub/a.py"], cwd=r, check=True)  # 只暂存
            names = [p.name for p in CA._tracked(r)]
            self.assertEqual(names, ["a.py"])


class Audit(unittest.TestCase):
    def test_counts_literal_next_to_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            _mk(r, "tool.py", "def f(x):\n"
                              "    if x > 30:\n"
                              "        return 'WARN'\n"
                              "    return 'OK'\n")
            got = A.scan(r)
            self.assertEqual(got["total"], 1)          # 只数「比较那行」，判词行不重复计
            self.assertIn("tool.py", got["files"])

    def test_skips_comments_archive_and_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            _mk(r, "tool.py", "# x > 30 WARN 注释不算\n"
                              "y = list(range(3))\n")
            _mk(r, "archive/old.py", "if a >= 3:\n    return 'FAIL'\n")
            _mk(r, "tests/t.py", "if a >= 3:\n    return 'FAIL'\n")
            self.assertEqual(A.scan(r)["total"], 0)

    def test_check_flags_new_and_reports_shrink(self):
        base = {"files": {"a.py": [1]}, "total": 1}
        worse = {"files": {"a.py": [1, 2, 3]}, "total": 3}
        better = {"files": {"a.py": []}, "total": 0}
        self.assertTrue(A.diff(base, worse)["worse"])
        shr = A.diff(worse, better)
        self.assertFalse(shr["worse"])                 # 减少不是红
        self.assertTrue(any(x.startswith("-a.py") for x in shr["better"]))

    def test_docstring_mentions_are_not_judgments(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            _mk(r, "tool.py", '"""说明：> 1.6 视为跟腿走、< 0.5 视为僵。"""\n'
                              "def f(x):\n    return x\n")
            self.assertEqual(A.scan(r)["total"], 0)

    def test_string_internals_are_not_thresholds(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            _mk(r, "tool.py", 'def f(x, y):\n'
                              '    print(f"{x:<4} {y:>4}")\n'
                              '    if x == 0:\n'
                              '        return "WARN"\n'
                              '    if y != 1:\n'
                              '        return "FAIL"\n')
            self.assertEqual(A.scan(r)["total"], 0)

    def test_real_threshold_still_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            _mk(r, "tool.py", 'def f(d):\n    if d > 2:\n        return "FAIL"\n')
            self.assertEqual(A.scan(r)["total"], 1)

    def test_kind_classifies_three_ways(self):
        self.assertEqual(A.kind("if d < 1e-6:"), "tolerance")
        self.assertEqual(A.kind("if x < 0.90:"), "threshold")
        self.assertEqual(A.kind("if x > 150:"), "structural")
        self.assertEqual(A.kind("ELONG_M = float(P[\"elong_m\"])  # 只看 >10mm 的真撕"), "structural")

    def test_baseline_is_sorted_and_negative(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            _mk(r, "tool.py", "if v <= 0.5:\n    return 'FAIL'\n")
            cur = A.scan(r)
            self.assertEqual(cur["files"]["tool.py"], [1])


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
