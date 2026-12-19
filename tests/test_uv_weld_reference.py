# -*- coding: utf-8 -*-
"""tests for uv/uv_weld_reference.py + 默认参照物入口。"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import paths
from uv import uv_weld_reference as R
from uv import uv_weld_matrix as M
from uv import uv_semantic_core as core
from uv import uv_incremental_weld as W


TWO_QUADS_OBJ = """# two UV islands, duplicated 3D seam vertices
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


class TestReferenceFixture(unittest.TestCase):
    def test_default_reference_manifest_is_self_contained_and_legal(self):
        mp = paths.uv_weld_reference_manifest()
        self.assertTrue(mp.is_file(), mp)
        ref = R.load_manifest(str(mp))
        self.assertIsNotNone(ref["obj"])
        self.assertIsNotNone(ref["cut_edges"])
        self.assertTrue(os.path.isfile(ref["obj"]), ref["obj"])
        self.assertTrue(os.path.isfile(ref["cut_edges"]), ref["cut_edges"])
        meta = ref["meta"]
        self.assertEqual(meta["kind"], "local_reference_fixture")
        self.assertFalse(meta["is_original_target"])
        stats = meta["stats"]
        self.assertGreaterEqual(stats["faces"], 1000)
        self.assertEqual(stats["islands"], 6)
        self.assertLess(abs(stats["cut_length_mm"] - 500.0), 10.0)
        V, VT, F, FT = core.load_obj(ref["obj"])
        ok, info = W._legal_on_faces(V, VT, F, FT, list(range(len(F))))
        self.assertTrue(ok, info)
        with open(ref["cut_edges"], encoding="utf-8") as fh:
            raw = json.load(fh)
        cut = raw["cut_edges"]
        self.assertLess(abs(W.seam_cut_length_mm(V, cut) - stats["cut_length_mm"]), 0.01)
        self.assertGreater(len(W.resolve_corner_pairs(F, FT, cut)), 0)

    def test_env_override_changes_only_reference_dir(self):
        old = os.environ.get("RIGCHECK_UV_WELD_REFERENCE")
        try:
            with tempfile.TemporaryDirectory() as td:
                os.environ["RIGCHECK_UV_WELD_REFERENCE"] = td
                self.assertEqual(paths.uv_weld_reference_dir(), paths.Path(td))
                self.assertEqual(paths.uv_weld_reference_manifest(), paths.Path(td) / "manifest.json")
        finally:
            if old is None:
                os.environ.pop("RIGCHECK_UV_WELD_REFERENCE", None)
            else:
                os.environ["RIGCHECK_UV_WELD_REFERENCE"] = old

    def test_extract_welds_duplicate_vertices_and_finds_seam(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src.obj")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(TWO_QUADS_OBJ)
            out = os.path.join(td, "ref")
            m = R.write_reference(out, src, [0, 1], target_cut_mm=None, name="unit")
            self.assertEqual(m["stats"]["faces"], 2)
            self.assertEqual(m["stats"]["vertices"], 6)  # 8 源顶点焊成 6 个
            self.assertEqual(m["stats"]["islands"], 2)
            self.assertEqual(m["stats"]["cut_edges"], 1)
            self.assertAlmostEqual(m["stats"]["cut_length_mm"], 1000.0, places=3)
            ref = R.load_manifest(os.path.join(out, "manifest.json"))
            self.assertTrue(os.path.isfile(ref["obj"]))
            self.assertTrue(os.path.isfile(ref["cut_edges"]))
            V, VT, F, FT = core.load_obj(ref["obj"])
            with open(ref["cut_edges"], encoding="utf-8") as fh:
                cut = json.load(fh)["cut_edges"]
            pairs = W.resolve_corner_pairs(F, FT, cut)
            self.assertGreaterEqual(len(pairs), 2)
            res = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=1, max_rings=4)
            self.assertEqual(res["status"], "WELDED", res["report"])

    def test_matrix_cli_accepts_reference_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "a0.json")
            rc = M.main(["--reference", str(paths.uv_weld_reference_manifest()),
                         "--experiments", "A0", "--out", out])
            self.assertEqual(rc, 0)
            with open(out, encoding="utf-8") as fh:
                s = json.load(fh)
            row = s["experiments"][0]
            self.assertEqual(row["status"], "LEGAL_UNCHANGED")
            self.assertTrue(row["legal"])
            self.assertEqual(s["reference"]["kind"], "local_reference_fixture")
            self.assertFalse(s["reference"]["is_original_target"])
            self.assertEqual(s["input"], s["reference"]["manifest"].replace("manifest.json", "ref.obj"))


if __name__ == "__main__":
    unittest.main()
