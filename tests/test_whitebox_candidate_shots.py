# -*- coding: utf-8 -*-
"""test_whitebox_candidate_shots.py — 候选局部几何截图与标注模板契约测试。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_candidate_shots as shots  # noqa: E402
from diagnostics.experiment import whitebox_label_sheet as ls  # noqa: E402
from proc_io import run_capture  # noqa: E402


def _write_two_tets(path):
    verts = [
        (0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 0.0), (0.0, 0.0, 0.1),
        (0.05, 0.05, 0.05), (0.15, 0.05, 0.05), (0.05, 0.15, 0.05), (0.05, 0.05, 0.15),
    ]
    faces = [
        (1, 2, 3), (1, 4, 2), (2, 4, 3), (3, 4, 1),
        (5, 6, 7), (5, 8, 6), (6, 8, 7), (7, 8, 5),
    ]
    lines = ["v %f %f %f" % v for v in verts]
    lines += ["f %d %d %d" % f for f in faces]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


class WhiteboxCandidateShots(unittest.TestCase):
    def test_script_help_without_pythonpath(self):
        with tempfile.TemporaryDirectory() as td:
            result = run_capture([sys.executable, "-E", shots.__file__, "--help"], cwd=td)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--sheet", result.stdout)
    def test_render_manifest_template_and_index(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            obj = td / "two_tets.obj"
            _write_two_tets(obj)
            key = "/reports/two_tets_g1gate.json"
            sheet = {
                "assets": [{
                    "asset": str(obj), "key": key, "items": [
                        {"id": key + "#SI#0-4", "rule": "SELF_INTERSECT",
                         "face_a": 0, "face_b": 4, "type": "TRANSVERSE",
                         "parts": [0, 1], "position": [0.04, 0.04, 0.04],
                         "pen_mm": 12.5, "out_mm": 0.4, "label": None},
                        {"id": key + "#CTRL#1", "rule": "CONTROL", "part": 1,
                         "center": [0.05, 0.05, 0.05], "faces": 4,
                         "reason": "ok", "label": None},
                    ],
                }],
            }
            asset = sheet["assets"][0]
            asset["face_order"] = ls.extract_asset(obj, self_intersect=False)["face_order"]
            for item in asset["items"]:
                item["candidate_ref"] = ls.candidate_ref(asset["face_order"], item)
            sp = td / "sheet.json"
            sp.write_text(json.dumps(sheet, ensure_ascii=False), encoding="utf-8")
            out = td / "out"
            rc = shots.main(["--sheet", str(sp), "--out-dir", str(out)])
            self.assertEqual(rc, 0)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["rendered"], 2)
            self.assertEqual(manifest["failed"], 0)
            for c in manifest["candidates"]:
                for rel in (c["local_png"], c["context_png"]):
                    p = out / rel
                    self.assertTrue(p.exists())
                    with Image.open(p) as im:
                        self.assertEqual(im.size, (shots.W, shots.H))
            tpl = json.loads((out / "labels_template.json").read_text(encoding="utf-8"))
            sid = key + "#SI#0-4"
            self.assertIn(sid, tpl)
            self.assertIsNone(tpl[sid]["label"])
            self.assertEqual(tpl[sid]["candidate_ref"], asset["items"][0]["candidate_ref"])
            self.assertEqual(manifest["candidates"][0]["face_order"], asset["face_order"])
            self.assertEqual(len(tpl[sid]["evidence"]), 2)
            for field in ("annotator", "review_status", "reviewed_at", "basis"):
                self.assertIn(field, tpl[sid])
            self.assertIn("index.md", [p.name for p in out.iterdir()])
            idx = (out / "index.md").read_text(encoding="utf-8")
            self.assertIn(sid, idx)
            self.assertIn("local.png", idx)

    def test_live_sheet_rejects_same_path_reordered_faces_and_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            obj = root / "asset.obj"
            _write_two_tets(obj)
            asset = ls.extract_asset(obj, self_intersect=False)
            sp = root / "sheet.json"
            out = root / "out"

            def run():
                sp.write_text(json.dumps({"assets": [asset]}), encoding="utf-8")
                return shots.main(["--sheet", str(sp), "--out-dir", str(out),
                                   "--limit", "1"])

            self.assertEqual(run(), 0)
            manifest = json.loads((out / "manifest.json").read_text())
            candidate = manifest["candidates"][0]
            saved = (out / candidate["local_png"]).read_bytes()
            original = obj.read_text().splitlines()
            obj.write_text("\n".join(original[:8] + original[8:][::-1]) + "\n")
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["rendered"], 0)
            self.assertIn("source_mismatch", manifest["errors"][0]["error"])
            self.assertEqual((out / candidate["local_png"]).read_bytes(), saved)
            self.assertEqual(json.loads((out / "labels_template.json").read_text()), {})

            obj.write_text("\n".join(original) + "\n")
            proof = asset["face_order"].copy()
            asset["face_order"]["indices_sha256"] = "0" * 64
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertIn("face_order_mismatch", manifest["errors"][0]["error"])

            asset["face_order"] = proof
            asset["items"][0]["part"] += 1
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertIn("candidate_ref_mismatch", manifest["errors"][0]["error"])

            self.assertEqual(shots.main(["--sheet", str(sp), "--out-dir", str(out),
                                         "--ids", "not-present"]), 2)
            self.assertEqual(json.loads((out / "manifest.json").read_text())["rendered"], 0)
            asset.pop("face_order")
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertIn("missing_source_proof", manifest["errors"][0]["error"])

    def test_select_items_filters_rule_and_ids(self):
        sheet = {"assets": [{"asset": "a.obj", "items": [
            {"id": "a#SI#1-2", "rule": "SELF_INTERSECT"},
            {"id": "a#WELD#0-1", "rule": "WELD_STUCK"},
            {"id": "a#CTRL#2", "rule": "CONTROL"},
        ]}]}
        got = shots.select_items(sheet, ids="a#SI#1-2,a#CTRL#2")
        self.assertEqual([it["id"] for _, it in got], ["a#SI#1-2", "a#CTRL#2"])
        got = shots.select_items(sheet, rules="WELD_STUCK")
        self.assertEqual([it["id"] for _, it in got], ["a#WELD#0-1"])
        got = shots.select_items(sheet, rules="CONTROL", limit=1)
        self.assertEqual(len(got), 1)


if __name__ == "__main__":
    unittest.main()