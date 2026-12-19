# -*- coding: utf-8 -*-
"""test_judge_sources.py — 工具产物 → 判词（TDD）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.weight import judge_sources as JS  # noqa: E402


class Sources(unittest.TestCase):
    def test_conflict_edges_is_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "r.json"
            p.write_text(json.dumps({"conflict_edges": 3, "conflict_verts": 5}), encoding="utf-8")
            c = JS.fix_weights_report(p)()["cards"][0]
            self.assertEqual(c["state"], "FAIL")
            self.assertIn("3", c["why"])

    def test_clean_report_is_unknown_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "r.json"
            p.write_text(json.dumps({"conflict_edges": 0, "conflict_verts": 0}), encoding="utf-8")
            c = JS.fix_weights_report(p)()["cards"][0]
            self.assertEqual(c["state"], "UNKNOWN")      # 没测拖拽，不许当绿

    def test_missing_report_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = JS.fix_weights_report(Path(tmp) / "nope.json")()["cards"][0]
            self.assertEqual(c["state"], "UNKNOWN")
            self.assertIn("未落盘", c["why"])

    def test_reads_fresh_each_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "r.json"
            p.write_text(json.dumps({"conflict_edges": 0}), encoding="utf-8")
            j = JS.fix_weights_report(p)
            j()
            p.write_text(json.dumps({"conflict_edges": 2}), encoding="utf-8")
            self.assertEqual(j()["cards"][0]["state"], "FAIL")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
