# -*- coding: utf-8 -*-
"""test_whitebox_challenge.py — 可控缺陷挑战集的契约测试。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_challenge as wc  # noqa: E402


def _write_closed_box(path, s=0.1):
    lines = []
    for x, y, z in wc.BOX_V:
        lines.append("v %.6f %.6f %.6f" % (x * s, y * s, z * s))
    for q in wc.BOX_F:
        lines.append("f " + " ".join(str(i) for i in q))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


class WhiteboxChallenge(unittest.TestCase):
    def test_obj_layout_and_variant_injection(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.obj"
            _write_closed_box(src, s=0.2)
            text = src.read_text(encoding="utf-8")
            nv, bbox = wc.read_obj_layout(text)
            self.assertEqual(nv, 8)
            self.assertAlmostEqual(bbox[0], -0.2)
            self.assertAlmostEqual(bbox[1], 0.2)
            dst = Path(td) / "dst.obj"
            blks = wc.variant_blocks(bbox, 0.4)
            wc.write_variant(src, dst, blks["buried_defect"])
            nv2, _ = wc.read_obj_layout(dst.read_text(encoding="utf-8"))
            self.assertEqual(nv2, nv + 8 + 4)
            dup = Path(td) / "dup.obj"
            wc.write_variant(src, dup, (), dup_faces=2)
            self.assertEqual(sum(1 for ln in dup.read_text(encoding="utf-8").splitlines()
                                 if ln.startswith("f ")), 8)

    def test_audit_asset_targets_fire_and_controls_stay_quiet(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "box.obj"
            _write_closed_box(src, s=0.2)
            res = wc.audit_asset(src, td, with_si=True)
        m = lambda k: res["variants"][k]["metrics"]
        base = res["base"]["metrics"]
        self.assertGreater(m("dup_defect")["duplicate_faces"], base["duplicate_faces"])
        self.assertEqual(m("buried_normal")["buried_pairs"], base["buried_pairs"])
        self.assertGreater(m("buried_defect")["buried_significant"],
                           base["buried_significant"])
        self.assertEqual(m("threshold_4")["buried_pairs"], base["buried_pairs"])
        self.assertGreater(m("threshold_6")["buried_pairs"], base["buried_pairs"])
        self.assertEqual(m("inner_normal")["inner_candidates"], base["inner_candidates"])
        self.assertGreater(m("inner_defect")["inner_candidates"], base["inner_candidates"])
        self.assertEqual(m("si_normal")["self_intersect_deep"],
                         base["self_intersect_deep"])
        self.assertGreater(m("si_defect")["self_intersect_deep"],
                           base["self_intersect_deep"])
        self.assertEqual(m("weld_normal")["weld_stuck_flag"], base["weld_stuck_flag"])
        self.assertGreater(m("weld_defect")["weld_stuck_flag"],
                           base["weld_stuck_flag"])

    def test_summarize_and_cli_contract(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "box.obj"
            _write_closed_box(src, s=0.2)
            res = wc.audit_asset(src, td, with_si=False)
            rows = {r["case"]: r for r in wc.summarize([res])}
            self.assertEqual(rows["duplicate_faces"]["expected_count"], 1)
            self.assertEqual(rows["buried_defect"]["expected_count"], 1)
            self.assertEqual(rows["weld_normal"]["expected_count"], 1)
            self.assertEqual(rows["weld_defect"]["tested"], 1)
            self.assertEqual(rows["weld_defect"]["expected_count"], 1)
            self.assertEqual(rows["si_normal"]["tested"], 0)
            j, md = str(Path(td) / "o.json"), str(Path(td) / "o.md")
            # 通过内部函数生成报告，避免 CLI 扫描真实 report 目录
            doc = {"experiment": wc.EXPERIMENT, "assets": [res], "summary": wc.summarize([res])}
            Path(md).write_text(wc.to_markdown(doc), encoding="utf-8")
            Path(j).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            text = Path(md).read_text(encoding="utf-8")
            self.assertIn("挑战", text)
            self.assertIn("buried_defect", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)