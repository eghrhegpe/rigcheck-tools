# -*- coding: utf-8 -*-
"""tests for tools/uv/uv_weld_reference.py + 默认参照物入口。"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np
import paths
from tools.uv import uv_weld_reference as R
from tools.uv import uv_weld_matrix as M
from tools.uv import uv_semantic_core as core
from tools.uv import uv_incremental_weld as W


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
        self.assertEqual(stats["islands"], 22)
        self.assertEqual(stats["cut_edges"], 27)
        self.assertLess(abs(stats["cut_length_mm"] - 500.0), 10.0)
        V, VT, F, FT = core.load_obj(ref["obj"])
        ok, info = W._legal_on_faces(V, VT, F, FT, list(range(len(F))))
        self.assertTrue(ok, info)
        with open(ref["cut_edges"], encoding="utf-8") as fh:
            raw = json.load(fh)
        cut = raw["cut_edges"]
        self.assertLess(abs(W.seam_cut_length_mm(V, cut) - stats["cut_length_mm"]), 0.01)
        self.assertGreater(len(W.resolve_corner_pairs(F, FT, cut)), 0)
        # 抽离后必须恰好 22 个 UV 岛 / 22 个 vt 连通片，且切口文件覆盖所有真实跨岛缝
        labels, n_labels = R.face_island_labels(V, VT, F, FT)
        self.assertEqual(n_labels, 22)
        _comp, comp_groups = W._vt_components(F, FT, len(VT))
        self.assertEqual(len(comp_groups), 22)
        recs = R.seam_edges(V, VT, F, FT, labels)
        self.assertEqual(len(recs), len(cut))
        self.assertEqual({tuple(sorted(r["edge"])) for r in recs},
                         {tuple(sorted(e)) for e in cut})
        self.assertLess(abs(sum(r["length_mm"] for r in recs) - stats["cut_length_mm"]), 0.01)

    def test_reference_full_cut_keeps_legal_direct_snap(self):
        ref = R.load_manifest(str(paths.uv_weld_reference_manifest()))
        V, VT, F, FT = core.load_obj(ref["obj"])
        with open(ref["cut_edges"], encoding="utf-8") as fh:
            cut = json.load(fh)["cut_edges"]
        _, report = M.run_experiment(V, VT, F, FT, cut, "B2", rings=2, max_rings=2)
        self.assertEqual(report["status"], "WELDED", report)
        self.assertEqual(report["reason"], "rigid_prealign_snap_closed_and_legal", report)
        self.assertEqual(report["final_audit"]["flipped"], 0)
        self.assertEqual(report["final_audit"]["overlaps"], 0)

    def test_canonicalize_uv_corners_merges_duplicate_vt_within_island(self):
        # 同一 UV 岛内共享边坐标连续，但右侧面复制了一套 vt 索引；
        # 归并后应恢复为单个 vt 连通片，且岛数仍为 1。
        V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
        VT = [[0, 0], [1, 0], [1, 1], [0, 1], [1, 0], [1, 1], [2, 1], [2, 0]]
        F = [[0, 1, 2, 3]]
        FT = [[0, 1, 2, 3]]
        V2 = V + [[2, 0, 0], [2, 1, 0]]
        F2 = F + [[1, 4, 5, 2]]
        FT2 = FT + [[4, 7, 6, 5]]
        labels, n = R.face_island_labels(V2, VT, F2, FT2)
        self.assertEqual(n, 1)
        _comp0, g0 = W._vt_components(F2, FT2, len(VT))
        self.assertEqual(len(g0), 2)
        VT3, FT3 = R.canonicalize_uv_corners(V2, VT, F2, FT2)
        self.assertEqual(len(VT3), 6)
        labels3, n3 = R.face_island_labels(V2, VT3, F2, FT3)
        self.assertEqual(n3, 1)
        _comp1, g1 = W._vt_components(F2, FT3, len(VT3))
        self.assertEqual(len(g1), 1)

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


    def test_extract_patch_options_and_call_modes(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src.obj")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(TWO_QUADS_OBJ)
            V, VT, F, FT = core.load_obj(src)
        self.assertEqual(R.normalize_extract_patch_params(), {"target_cut_mm": None})
        base = R.extract_patch(V, VT, F, FT, [0, 1])
        pos = R.extract_patch(V, VT, F, FT, [0, 1], 0.5)
        kw = R.extract_patch(V, VT, F, FT, [0, 1], target_cut_mm=0.5)
        par = R.extract_patch(V, VT, F, FT, [0, 1], params={"target_cut_mm": 0.5})
        for got in (pos, kw, par):
            self.assertEqual(got[5], pos[5])
            self.assertEqual(got[4], pos[4])
            np.testing.assert_array_equal(got[0], pos[0])
        np.testing.assert_array_equal(base[0], pos[0])
        self.assertEqual(base[5], pos[5])
        par_none = R.extract_patch(V, VT, F, FT, [0, 1], params={"target_cut_mm": None})
        np.testing.assert_array_equal(par_none[0], base[0])
        self.assertEqual(par_none[5], base[5])
        par_override = R.extract_patch(V, VT, F, FT, [0, 1],
                                       params={"target_cut_mm": 0.0}, target_cut_mm=None)
        np.testing.assert_array_equal(par_override[0], base[0])
        self.assertEqual(par_override[5], base[5])
        for bad_call, error in (
            (lambda: R.normalize_extract_patch_params({"nope": 1}), ValueError),
            (lambda: R.normalize_extract_patch_params(nope=1), TypeError),
            (lambda: R.extract_patch(V, VT, F, FT, [0, 1], 0.5,
                                     target_cut_mm=0.5), TypeError),
            (lambda: R.extract_patch(V, VT, F, FT, [0, 1], 0.5,
                                     params={"target_cut_mm": 0.5}), TypeError),
            (lambda: R.extract_patch(V, VT, F, FT, [0, 1], foo=1), TypeError),
            (lambda: R.extract_patch(V, VT, F, FT, [0, 1], 0.5, 1), TypeError),
        ):
            with self.assertRaises(error):
                bad_call()


    def test_write_patch_obj_options_and_call_modes(self):
        with tempfile.TemporaryDirectory() as td:
            V = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
            VT = [[.1, .2], [.8, .2], [.1, .9]]
            F, FT = [[0, 1, 2]], [[0, 1, 2]]
            self.assertEqual(R.normalize_write_patch_obj_params(),
                             {"name": "uv_weld_reference"})

            def dump(label, *args, **kwargs):
                path = os.path.join(td, label + ".obj")
                ret = R.write_patch_obj(path, V, VT, F, FT, *args, **kwargs)
                self.assertEqual(ret, path)
                with open(path, encoding="utf-8") as fh:
                    return fh.read()

            base = dump("base")
            self.assertTrue(base.startswith("# uv_weld_reference\n"))
            custom = dump("custom", "custom")
            self.assertTrue(custom.startswith("# custom\n"))
            for got in (dump("pos", "custom"), dump("kw", name="custom"),
                        dump("par", params={"name": "custom"})):
                self.assertEqual(got, custom)
            self.assertEqual(dump("par_none", params={"name": None}).splitlines()[0], "# None")
            self.assertEqual(dump("override", params={"name": "x"},
                                  name="uv_weld_reference"), base)
            self.assertEqual(dump("empty", params={}), base)
            for bad_call, error in (
                (lambda: R.normalize_write_patch_obj_params({"nope": 1}), ValueError),
                (lambda: R.normalize_write_patch_obj_params(nope=1), TypeError),
                (lambda: R.write_patch_obj("x", V, VT, F, FT, "custom", name="custom"), TypeError),
                (lambda: R.write_patch_obj("x", V, VT, F, FT, "custom",
                                           params={"name": "custom"}), TypeError),
                (lambda: R.write_patch_obj("x", V, VT, F, FT, foo=1), TypeError),
                (lambda: R.write_patch_obj("x", V, VT, F, FT, "custom", 1), TypeError),
            ):
                with self.assertRaises(error):
                    bad_call()


if __name__ == "__main__":
    unittest.main()
