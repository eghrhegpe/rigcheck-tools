# -*- coding: utf-8 -*-
"""ratchet.apply_ratchet 单测：按文件额度只拦增量、降额提示收紧、raw 全量模式。"""
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from infrastructure.lint.ratchet import apply_ratchet  # noqa: E402


class RatchetTest(unittest.TestCase):
    def test_only_overflow_is_new_and_baseline_shrinks_flagged(self):
        hits = [("a.py", 9, "late"), ("a.py", 1, "early"), ("a.py", 5, "mid")]
        r = apply_ratchet(hits, {"a.py": 2, "gone.py": 1})
        self.assertEqual(r["new"], [("a.py", 9, "late")])
        self.assertEqual(r["debt"], 3)
        self.assertEqual(r["files"], 1)
        self.assertEqual(r["frozen"], 3)
        self.assertEqual(r["shrunk"], ["gone.py"])

    def test_new_file_without_quota_all_reported(self):
        r = apply_ratchet([("new.py", 3, "x"), ("new.py", 7, "y")], {"old.py": 2})
        self.assertEqual(len(r["new"]), 2)
        self.assertEqual(r["shrunk"], ["old.py"])

    def test_raw_reports_all_and_templates_carry_allow(self):
        hits = [("a.py", 5, "why"), ("a.py", 1, "why"), ("a.py", 3, "why")]
        r = apply_ratchet(hits, {"a.py": 2}, raw=True,
                          suffix="（冻结 {allow}）")
        self.assertEqual(r["new"], [("a.py", 1, "why（冻结 2）"),
                                    ("a.py", 3, "why（冻结 2）"),
                                    ("a.py", 5, "why（冻结 2）")])
        r2 = apply_ratchet(hits, {"a.py": 2}, message="固定（{allow}）")
        self.assertEqual(r2["new"], [("a.py", 5, "固定（2）")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
