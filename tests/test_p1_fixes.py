# -*- coding: utf-8 -*-
"""test_p1_fixes.py — 审查 P1/P2 中不依赖 Blender 的确定性修复回归。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from infrastructure.registry import archive  # noqa: E402
from tools.gate import action_gate as AG  # noqa: E402
from tools.part import align_workbench as AW  # noqa: E402
from core import actiongate as ag  # noqa: E402


class P1Fixes(unittest.TestCase):
    def test_archive_import_multi_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for n in ("mod_a", "mod_b", "mod_c", "mod_d"):
                (d / f"{n}.py").write_text("x = 1\n", encoding="utf-8")
            src = d / "consumer.py"
            text = "import mod_a, mod_b as bb\nfrom mod_c import x, y\n# import mod_d\n"
            src.write_text(text, encoding="utf-8")
            with patch.object(archive, "HERE", d):
                got = archive._imported([src], {src: text})
            self.assertEqual(got, {"mod_a", "mod_b", "mod_c"})

    def test_action_gate_obj_negative_indices(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / "m.obj"
            obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\nf 1 2 3\n", encoding="utf-8")
            V, F, _ = AG._read_obj(str(obj))
            self.assertEqual(len(V), 3)
            self.assertEqual(F, [[0, 1, 2], [0, 1, 2]])

    def test_action_gate_plan_syncs_rejected_and_out_of_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / "m.obj"
            obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\nf 1 2 3\nf 2 4 3\n", encoding="utf-8")
            plan = {"m.obj": {"file": "m.obj", "items": [
                {"face": 0, "action": "删面重建"},
                {"face": 99, "action": "删面重建"},
            ]}}
            fake = {"accepted": [], "rejected": [{"face": 0, "reason": "mock reject"}],
                    "unresolved": [], "invalid_ids": [], "duplicate_ids": 0, "batches": 1}
            with patch.object(ag, "plan_deletes", return_value=fake):
                res = AG.gate_plan(plan, tmp, verbose=False)
            out = res["m.obj"]
            i0, i1 = out["items"]
            self.assertFalse(i0["permitted"])
            self.assertEqual(i0["final_action"], ag.DOWNGRADE)
            self.assertIn("mock reject", i0["gate_reason"])
            self.assertFalse(i1["permitted"])
            self.assertIn("越界", i1["gate_reason"])
            self.assertEqual(out["summary"]["permitted"], 0)
            self.assertEqual(out["summary"]["accepted"], 0)

    def test_align_workbench_bbox_accepts_rgb(self):
        from PIL import Image
        im = Image.new("RGB", (4, 5), (255, 255, 255))
        self.assertEqual(AW._bbox(im, thr=18), (0, 0, 3, 4))


if __name__ == "__main__":
    unittest.main()
