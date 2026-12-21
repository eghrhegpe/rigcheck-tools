# -*- coding: utf-8 -*-
"""test_whitebox_label_sheet.py — 逐候选证据标注表与精确率计分的契约测试。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_label_sheet as ls  # noqa: E402
from diagnostics.experiment import whitebox_challenge as wc  # noqa: E402


def _box_with_sheet(path):
    lines = []
    for x, y, z in wc.BOX_V:
        lines.append("v %.6f %.6f %.6f" % (x * 0.1, y * 0.1, z * 0.1))
    for q in wc.BOX_F:
        lines.append("f " + " ".join(str(i) for i in q))
    for x, y, z in [(0.03, 0.0, -0.03), (-0.03, 0.0, -0.03),
                    (-0.03, 0.0, 0.03), (0.03, 0.0, 0.03)]:
        lines.append("v %.6f %.6f %.6f" % (x, y, z))
    lines += ["f 9 10 11", "f 9 11 12"]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


class WhiteboxLabelSheet(unittest.TestCase):
    def test_extract_buried_candidate_has_stable_id_and_geometry(self):
        with tempfile.TemporaryDirectory() as td:
            src = _box_with_sheet(Path(td) / "asset.obj")
            a = ls.extract_asset(src, "report/v1_g1gate.json")
        buried = [it for it in a["items"] if it["rule"] == "BURIED_SHEET"]
        self.assertEqual(len(buried), 1)
        it = buried[0]
        self.assertTrue(it["id"].startswith("report/v1_g1gate.json#BURIED#"))
        self.assertEqual((it["source_part"], it["target_shell"]), (1, 0))
        self.assertGreater(it["fraction"], 0.9)
        self.assertEqual(len(it["center"]), 3)
        self.assertIsNone(it["label"])
        ids = [x["id"] for x in a["items"]]
        self.assertEqual(len(ids), len(set(ids)))
        ctrl = [it for it in a["items"] if it["rule"] == "CONTROL"]
        self.assertEqual(len(ctrl), 2)  # 两个未提醒件全部抽中
        self.assertTrue(all(it["id"].endswith(tuple(f"#CTRL#{i}" for i in (0, 1)))
                            or "#CTRL#" in it["id"] for it in ctrl))
        self.assertEqual(a["control_sampling_fraction"], 1.0)

    def test_score_labels_computes_precision_and_rejects_bad_label(self):
        items = [
            {"id": "a#PART#0", "rule": "PART_WARN"},
            {"id": "b#PART#1", "rule": "PART_WARN"},
            {"id": "c#PART#2", "rule": "PART_WARN"},
            {"id": "d#BURIED#0-1", "rule": "BURIED_SHEET"},
            {"id": "e#CTRL#9", "rule": "CONTROL"},
        ]
        labels = {"a#PART#0": "T", "b#PART#1": "A", "c#PART#2": "?"}
        got = ls.score_alert_items(items, labels)
        self.assertEqual(got["PART_WARN"]["T"], 1)
        self.assertEqual(got["PART_WARN"]["A"], 1)
        self.assertEqual(got["PART_WARN"]["?"], 1)
        self.assertEqual(got["PART_WARN"]["precision"], 0.5)
        self.assertEqual(got["BURIED_SHEET"]["unlabeled"], 1)
        self.assertIsNone(got["BURIED_SHEET"]["precision"])
        got2 = ls.score_alert_items(items, {"e#CTRL#9": "T"})
        self.assertEqual(got2["CONTROL"]["missed_defects"], 1)
        self.assertIsNone(got2["CONTROL"]["precision"])
        with self.assertRaises(ValueError):
            ls.score_alert_items(items, {"a#PART#0": "X"})

    def test_markdown_contains_candidates_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            src = _box_with_sheet(Path(td) / "asset.obj")
            a = ls.extract_asset(src, "k")
        doc = {"experiment": ls.EXPERIMENT, "assets": [a],
               "counts": {"assets": 1, "part_alerts": 0,
                          "buried_alerts": sum(1 for x in a["items"] if x["rule"] == "BURIED_SHEET")},
               "label_summary": ls.score_alert_items(a["items"], {})}
        md = ls.to_markdown(doc)
        self.assertIn("BURIED_SHEET", md)
        self.assertIn("#BURIED#", md)
        self.assertIn("精确率", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)