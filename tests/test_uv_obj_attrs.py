# -*- coding: utf-8 -*-
"""OBJ 属性保留契约：v/vt/vn 单次解析、逐面法线全有全无、绕向对齐与元数据保留。"""
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from core import mesh_io
from uv import uv_legalize as LG
from uv import uv_semantic_core as core


def _attr_obj():
    return "\n".join([
        "mtllib chars.mtl",
        "o Body",
        "g GroupA",
        "usemtl Skin",
        "s 1",
        "v 0 0 0", "v 1 0 0", "v 0 1 0",
        "vt 0.0 0.0", "vt 1.0 0.0", "vt 0.0 1.0",
        "vn 0 0 1", "vn 0 1 0", "vn 1 0 0",
        "f 1/1/1 2/2/2 3/3/3",
        "usemtl Trim",
        "s off",
        "f 3/3/3 1/1/1 2/2/2",
        "",
    ])


class TestObjAttributes(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="obj_attrs_")
        self.tmp = tempfile.mkdtemp(dir=self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_load_obj_vtn_single_parse_and_legacy_contracts(self):
        p = os.path.join(self.tmp, "a.obj")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join([
                "v 0 0 0", "v 1 0 0", "v 0 1 0",
                "vt 0 0", "vt 1 0",
                "vn 0 0 1", "vn 0 1 0", "vn 1 0 0",
                "f 1/1/1 2/2/2 3//3",
                "f -3/1/-3 -1/2/-2 -2/1/-1",
                "",
            ]))
        verts, vts, vns, faces = mesh_io.load_obj_vtn(p)
        self.assertEqual(len(verts), 3)
        self.assertEqual(len(vts), 2)
        self.assertEqual(len(vns), 3)
        self.assertEqual(faces[0], ([0, 1, 2], [0, 1, None], [0, 1, 2]))
        self.assertEqual(faces[1], ([0, 2, 1], [0, 1, 0], [0, 1, 2]))

        lv, lt, lf = core.load_obj_vt(p)
        self.assertEqual(len(lv), 3)
        self.assertEqual(lf[0], ([1, 2, 3], [1, 2, None]))
        self.assertEqual(lf[1], ([1, 3, 2], [1, 2, 1]))
        nvn, lfn = core.load_obj_vn(p)
        self.assertEqual(len(nvn), 3)
        self.assertEqual(lfn[0], [0, 1, 2])
        self.assertEqual(lfn[1], [0, 1, 2])

    def test_write_uv_obj_degrades_mixed_face_normals(self):
        p = os.path.join(self.tmp, "mixed.obj")
        V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
        VT = np.array([[0, 0], [1, 0], [0, 1], [1, 1]], float)
        F = np.array([[0, 1, 2], [1, 3, 2]], dtype=object)
        FT = np.array([[0, 1, 2], [1, 3, 2]], dtype=object)
        VN = np.array([[0, 0, 1], [0, 0, 1]], float)
        FN = [[0, 1, 0], [0, None, 1]]
        LG.write_uv_obj(p, V, VT, F, FT, VN=VN, FN=FN)
        with open(p, encoding="utf-8") as fh:
            face_lines = [ln for ln in fh if ln.startswith("f ")]
        self.assertEqual(len(face_lines), 2)
        f0 = face_lines[0].split()[1:]
        f1 = face_lines[1].split()[1:]
        self.assertTrue(all(len(tok.split("/")) == 3 for tok in f0), f0)
        self.assertTrue(all(len(tok.split("/")) == 2 for tok in f1),
                        f"同一面不得混用带法线与不带法线的角: {f1}")

    def test_align_obj_normals_accepts_rotation_rejects_reverse_and_partial(self):
        p = os.path.join(self.tmp, "src.obj")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(_attr_obj())
        V, VT, F, FT = core.load_obj(p)
        VN, FN = core.align_obj_normals(p, V, F, V, np.array([[1, 2, 0], [2, 0, 1]], dtype=object))
        self.assertIsNotNone(VN)
        self.assertEqual(FN[0], [1, 2, 0])
        self.assertEqual(FN[1], [2, 0, 1])
        self.assertTrue(np.allclose(VN[[1, 2, 0]], [[0, 1, 0], [1, 0, 0], [0, 0, 1]]))

        rev = np.array([[0, 2, 1], [0, 1, 2]], dtype=object)
        self.assertEqual(core.align_obj_normals(p, V, F, V, rev), (None, None))

        partial = os.path.join(self.tmp, "partial.obj")
        with open(partial, "w", encoding="utf-8") as fh:
            fh.write("\n".join([
                "v 0 0 0", "v 1 0 0", "v 0 1 0",
                "vt 0 0", "vt 1 0", "vt 0 1",
                "vn 0 0 1", "vn 0 0 1",
                "f 1/1/1 2/2 2 3/3/1", "",
            ]))
        Vp = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
        Fp = np.array([[0, 1, 2]], dtype=object)
        self.assertEqual(core.align_obj_normals(partial, Vp, Fp, Vp, Fp), (None, None))

    def test_write_uv_obj_preserving_keeps_normals_and_metadata(self):
        src = os.path.join(self.tmp, "src.obj")
        dst = os.path.join(self.tmp, "dst.obj")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(_attr_obj())
        V, VT, F, FT = core.load_obj(src)
        VT2 = VT.copy()
        VT2[:, 0] += 0.125
        F2 = np.array([[1, 2, 0], [2, 0, 1]], dtype=object)
        FT2 = np.array([[FT[0][1], FT[0][2], FT[0][0]],
                        [FT[1][2], FT[1][0], FT[1][1]]], dtype=object)
        info = LG.write_uv_obj_preserving(src, dst, V, VT2, F2, FT2, V, F)
        self.assertTrue(info["normals_preserved"])
        self.assertTrue(info["metadata_preserved"])
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns), 3)
        self.assertEqual(len(faces), 2)
        self.assertEqual(faces[0][2], [1, 2, 0])
        self.assertEqual(faces[1][2], [2, 0, 1])
        self.assertIn("mtllib chars.mtl", meta["mtllibs"])
        self.assertEqual(meta["face_states"][0],
                         ("o Body", "g GroupA", "usemtl Skin", "s 1"))
        self.assertEqual(meta["face_states"][1],
                         ("o Body", "g GroupA", "usemtl Trim", "s off"))

        # 几何/面序改变时不得错配属性：静默回退为无 vn/无元数据
        Vbad = V.copy()
        Vbad[0, 0] += 1.0
        info2 = LG.write_uv_obj_preserving(src, dst, Vbad, VT2, F, FT, V, F)
        self.assertFalse(info2["normals_preserved"])
        self.assertFalse(info2["metadata_preserved"])
        _, _, vns2, faces2, meta2 = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns2), 0)
        self.assertEqual(meta2["mtllibs"], [])
        self.assertTrue(all(all(n is None for n in row) for _, _, row in faces2))

    def test_micro_absorb_cli_preserves_normals_and_meta(self):
        from uv import uv_micro_absorb as MA
        src = os.path.join(self.tmp, "micro_src.obj")
        dst = os.path.join(self.tmp, "micro_dst.obj")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(_attr_obj())
        rc = MA.main([src, "--out", dst])
        self.assertEqual(rc, 0)
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns), 3)
        self.assertTrue(all(len(row) == 3 for row in faces))
        self.assertIn("mtllib chars.mtl", meta["mtllibs"])
        self.assertEqual(meta["face_states"][1][2], "usemtl Trim")

    def test_minimal_repair_cli_preserves_normals_and_meta(self):
        from uv import uv_minimal_repair as MR
        src = os.path.join(self.tmp, "mr_src.obj")
        dst = os.path.join(self.tmp, "mr_dst.obj")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(_attr_obj())
        rc = MR.main([src, "--out", dst, "--res", "512"])
        self.assertIn(rc, (0, 1, 2))
        self.assertTrue(os.path.isfile(dst))
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns), 3)
        self.assertTrue(all(len(row) == 3 for row in faces))
        self.assertEqual(meta["face_states"][0][2], "usemtl Skin")
        self.assertEqual(meta["face_states"][1][3], "s off")

    def test_auto_route_preserves_metadata_on_repair(self):
        from texgen import texgen_plan
        src = os.path.join(self.tmp, "ar_src.obj")
        dst = os.path.join(self.tmp, "ar_dst.obj")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("\n".join([
                "mtllib m.mtl",
                "o Head",
                "g Face",
                "usemtl Skin",
                "v 0 0 0", "v 1 0 0", "v 1 1 0", "v 0 1 0",
                "vt 0 0", "vt 0 0", "vt 0 0", "vt 0 0",
                "vn 0 0 1", "vn 0 0 1", "vn 0 0 1", "vn 0 0 1",
                "f 1/1/1 2/2/2 3/3/3 4/4/4",
                "",
            ]))
        dec = texgen_plan.decide_auto_route(src, out_path=dst, res=512)
        self.assertEqual(dec["status"], "accepted", dec)
        self.assertTrue(dec["normals_preserved"])
        self.assertTrue(dec["metadata_preserved"])
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns), 4)
        self.assertTrue(all(len(row) == 3 for row in faces))
        self.assertIn("mtllib m.mtl", meta["mtllibs"])
        self.assertEqual(meta["face_states"][0],
                         ("o Head", "g Face", "usemtl Skin", None))


if __name__ == "__main__":
    unittest.main()