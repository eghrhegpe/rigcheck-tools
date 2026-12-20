# -*- coding: utf-8 -*-
"""tests for tools/uv/uv_weld_survey.py — 全量真实切口排查器。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.uv import uv_weld_survey as S

TWO_QUADS_OBJ = """# two UV islands joined along a 3D edge, UV separated
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
v 1 0 0
v 2 0 0
v 2 1 0
v 1 1 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
vt 2 0
vt 3 0
vt 3 1
vt 2 1
f 1/1 2/2 3/3 4/4
f 5/5 6/6 7/7 8/8
"""


class TestWeldSurvey(unittest.TestCase):
    def _write_src(self, td):
        src = os.path.join(td, "src.obj")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(TWO_QUADS_OBJ)
        return src

    def test_survey_single_pair_solves_and_writes_json(self):
        with tempfile.TemporaryDirectory() as td:
            src = self._write_src(td)
            out = os.path.join(td, "survey.json")
            rc = S.main(["--obj", src, "--out", out, "--workers", "1",
                         "--max-faces", "100", "--rings", "1", "--max-rings", "4"])
            self.assertEqual(rc, 0)
            with open(out, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["kind"], "uv_weld_real_seam_survey")
            self.assertEqual(data["source"]["uv_islands"], 2)
            self.assertEqual(data["source"]["seam_pairs"], 1)
            self.assertEqual(data["counts"]["total"], 1)
            row = data["pairs"][0]
            self.assertEqual(row["faces"], 2)
            self.assertEqual(row["pre_cut_edges"], 1)
            self.assertFalse(row["extra_seams"])
            self.assertEqual(row["solver"]["status"], "WELDED")
            self.assertEqual(row["solver"]["reason"], "rigid_prealign_snap_closed_and_legal")

    def test_cli_preserves_report_bytes_and_intentional_replacement(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "nested" / "报告.json"
            result = {"counts": {"total": 0, "by_status": {}, "extra_seam_pairs": 0},
                      "runtime_s": 0.0, "label": "测试", "legacy_nan": float("nan")}
            args = ["--obj", "unused.obj", "--out", str(out)]
            with mock.patch.object(S, "survey", return_value=result):
                self.assertEqual(S.main(args), 0)
                out.write_bytes(b"old report")
                self.assertEqual(S.main(args), 0)
            expected = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
            self.assertEqual(out.read_bytes(), expected)

    def test_survey_respects_max_faces_skip(self):
        with tempfile.TemporaryDirectory() as td:
            src = self._write_src(td)
            data = S.survey(src, max_faces=1, workers=1, rings=1, max_rings=2)
            self.assertEqual(data["counts"]["by_status"].get("SKIPPED_TOO_LARGE"), 1)
            row = data["pairs"][0]
            self.assertEqual(row["solver"]["max_faces"], 1)
            self.assertNotIn("post_cut_edges", row)

    def test_survey_min_faces_filter(self):
        with tempfile.TemporaryDirectory() as td:
            src = self._write_src(td)
            data = S.survey(src, workers=1, min_faces=3)
            self.assertEqual(data["counts"]["total"], 0)
            self.assertEqual(data["options"]["min_faces"], 3)

    def test_survey_no_solver_mode(self):
        with tempfile.TemporaryDirectory() as td:
            src = self._write_src(td)
            data = S.survey(src, workers=1, run_solver=False)
            self.assertEqual(data["counts"]["by_status"].get("SKIPPED_NO_SOLVER"), 1)

    def test_unknown_option_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            src = self._write_src(td)
            with self.assertRaises(TypeError):
                S.survey(src, bogus_option=1)


if __name__ == "__main__":
    unittest.main()