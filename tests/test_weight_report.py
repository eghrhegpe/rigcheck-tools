# -*- coding: utf-8 -*-
"""test_weight_report.py — 诊断报告载荷（TDD）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.weight import weight_report as WR    # noqa: E402


class Report(unittest.TestCase):
    def test_nothing_to_fix_still_has_evidence(self):
        d = WR.payload(mesh="m", verts=842, deform_bones=36, pairs=["ARM-LEG"],
                       conflict_edges=0, conflict_verts=0, alpha=0.4, nothing_to_fix=True)
        self.assertTrue(d["nothing_to_fix"])
        self.assertEqual(d["conflict_edges"], 0)
        self.assertEqual(d["verts"], 842)
        self.assertIn("generated", d)

    def test_by_bone_sorted_desc(self):
        d = WR.payload(mesh="m", verts=10, deform_bones=2, pairs=[],
                       conflict_edges=1, conflict_verts=2, alpha=0.4,
                       modified_verts=3, by_bone={"a": 1, "b": 5})
        self.assertEqual(list(d["modified_by_dominant_bone"]), ["b", "a"])

    def test_write_roundtrip(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "r.json"
            WR.write(p, WR.payload(mesh="m", verts=1, deform_bones=1, pairs=[],
                                   conflict_edges=0, conflict_verts=0, alpha=0.4,
                                   nothing_to_fix=True))
            self.assertTrue(json.loads(p.read_text(encoding="utf-8"))["nothing_to_fix"])


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
