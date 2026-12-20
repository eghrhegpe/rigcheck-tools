# -*- coding: utf-8 -*-
"""OBJ 属性保留契约：单次解析、不可变值对象、逐面法线一致性、绕向对齐与元数据保留。"""
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from core import mesh_io
from tools.uv import uv_legalize as LG
from tools.uv import uv_semantic_core as core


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

        _, _, _, _, meta = mesh_io.load_obj_vtn(_write(self.tmp, "m.obj", _attr_obj()), with_meta=True)
        self.assertIsInstance(meta, mesh_io.ObjMetadata)
        self.assertEqual(meta.mtllibs, ("mtllib chars.mtl",))
        self.assertEqual(meta.face_states[0], mesh_io.ObjFaceState(
            o="o Body", g="g GroupA", usemtl="usemtl Skin", s="s 1"))
        self.assertEqual(meta.face_states[1], mesh_io.ObjFaceState(
            o="o Body", g="g GroupA", usemtl="usemtl Trim", s="s off"))

    def test_obj_attributes_value_object_invariants(self):
        with self.assertRaises(ValueError):
            mesh_io.ObjAttributes(normals=((0, 0, 1),))
        with self.assertRaises(ValueError):
            mesh_io.ObjAttributes(face_normals=((0, 1, 0),))
        with self.assertRaises(ValueError):
            mesh_io.ObjAttributes(normals=((0, 0, 1), (0, 0, 1)),
                                  face_normals=((0, 1, 0), (0, None, 1)))
        with self.assertRaises(ValueError):
            mesh_io.ObjAttributes(normals=((0, 0, 1),), face_normals=((-1, 0, 0),))
        with self.assertRaises(ValueError):
            mesh_io.ObjAttributes(normals=((0, 0, 1),), face_normals=((1, 0, 0),))
        with self.assertRaises(ValueError):
            mesh_io.ObjAttributes(
                normals=((0, 0, 1),), face_normals=((0, 0, 0),),
                metadata=mesh_io.ObjMetadata(face_states=(
                    mesh_io.ObjFaceState(), mesh_io.ObjFaceState())))

        # 元数据-only 也是合法值对象；无内容时 has_metadata=False
        self.assertFalse(mesh_io.ObjAttributes().has_metadata)
        self.assertTrue(mesh_io.ObjAttributes(metadata=mesh_io.ObjMetadata(
            mtllibs=("mtllib a.mtl",))).has_metadata)

    def test_write_uv_obj_uses_typed_attributes(self):
        p = os.path.join(self.tmp, "typed.obj")
        V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], float)
        VT = np.array([[0, 0], [1, 0], [0, 1], [1, 1]], float)
        F = np.array([[0, 1, 2], [1, 3, 2]], dtype=object)
        FT = np.array([[0, 1, 2], [1, 3, 2]], dtype=object)
        attrs = mesh_io.ObjAttributes(
            normals=((0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
            face_normals=((0, 1, 0), (0, 1, 0)),
            metadata=mesh_io.ObjMetadata(
                mtllibs=("mtllib m.mtl",),
                face_states=(mesh_io.ObjFaceState(o="o A", usemtl="usemtl Red"),
                             mesh_io.ObjFaceState(o="o A", usemtl="usemtl Blue"))))
        LG.write_uv_obj(p, V, VT, F, FT, attrs=attrs)
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(p, with_meta=True)
        self.assertEqual(len(vns), 2)
        self.assertTrue(all(len(row[2]) == 3 for row in faces))
        self.assertEqual(faces[0][2], [0, 1, 0])
        self.assertEqual(meta.mtllibs, ("mtllib m.mtl",))
        self.assertEqual(meta.face_states[0].usemtl, "usemtl Red")
        self.assertEqual(meta.face_states[1].usemtl, "usemtl Blue")

        # 元数据-only 合法且只输出 mtllib/面状态；不输出 vn
        p2 = os.path.join(self.tmp, "meta_only.obj")
        meta_only = mesh_io.ObjAttributes(metadata=mesh_io.ObjMetadata(
            mtllibs=("mtllib m.mtl",),
            face_states=(mesh_io.ObjFaceState(usemtl="usemtl Red"),) * 2))
        LG.write_uv_obj(p2, V, VT, F, FT, attrs=meta_only)
        _, _, vns2, faces2, meta2 = mesh_io.load_obj_vtn(p2, with_meta=True)
        self.assertEqual(len(vns2), 0)
        self.assertTrue(all(all(n is None for n in row[2]) for row in faces2))
        self.assertEqual(meta2.face_states[1].usemtl, "usemtl Red")

    def test_align_obj_attributes_accepts_rotation_rejects_reverse_and_partial(self):
        p = _write(self.tmp, "src.obj", _attr_obj())
        V, VT, F, FT = core.load_obj(p)
        attrs = mesh_io.align_obj_attributes(p, V, F, V, np.array([[1, 2, 0], [2, 0, 1]], dtype=object))
        self.assertIsInstance(attrs, mesh_io.ObjAttributes)
        self.assertTrue(attrs.has_normals)
        self.assertTrue(attrs.has_metadata)
        self.assertEqual(attrs.face_normals, ((1, 2, 0), (2, 0, 1)))
        self.assertTrue(np.allclose(np.asarray(attrs.normals)[[1, 2, 0]],
                                    [[0, 1, 0], [1, 0, 0], [0, 0, 1]]))

        rev = np.array([[0, 2, 1], [0, 1, 2]], dtype=object)
        self.assertIsNone(mesh_io.align_obj_attributes(p, V, F, V, rev))
        # 兼容入口保持旧 (VN, FN) 返回格式
        VN, FN = core.align_obj_normals(p, V, F, V, np.array([[1, 2, 0], [2, 0, 1]], dtype=object))
        self.assertIsNotNone(VN)
        self.assertEqual(FN, [[1, 2, 0], [2, 0, 1]])
        self.assertEqual(core.align_obj_normals(p, V, F, V, rev), (None, None))

        partial = _write(self.tmp, "partial.obj", "\n".join([
            "v 0 0 0", "v 1 0 0", "v 0 1 0",
            "vt 0 0", "vt 1 0", "vt 0 1",
            "vn 0 0 1", "vn 0 0 1",
            "f 1/1/1 2/2 2 3/3/1", "",
        ]))
        Vp = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
        Fp = np.array([[0, 1, 2]], dtype=object)
        self.assertIsNone(mesh_io.align_obj_attributes(partial, Vp, Fp, Vp, Fp))

    def test_write_uv_obj_preserving_keeps_normals_and_metadata(self):
        src = _write(self.tmp, "src.obj", _attr_obj())
        dst = os.path.join(self.tmp, "dst.obj")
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
        self.assertEqual(meta.mtllibs, ("mtllib chars.mtl",))
        self.assertEqual(meta.face_states[0], mesh_io.ObjFaceState(
            o="o Body", g="g GroupA", usemtl="usemtl Skin", s="s 1"))
        self.assertEqual(meta.face_states[1], mesh_io.ObjFaceState(
            o="o Body", g="g GroupA", usemtl="usemtl Trim", s="s off"))

        # 几何/面序改变时不得错配属性：静默回退为无 vn/无元数据
        Vbad = V.copy()
        Vbad[0, 0] += 1.0
        info2 = LG.write_uv_obj_preserving(src, dst, Vbad, VT2, F, FT, V, F)
        self.assertFalse(info2["normals_preserved"])
        self.assertFalse(info2["metadata_preserved"])
        _, _, vns2, faces2, meta2 = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns2), 0)
        self.assertEqual(meta2.mtllibs, ())
        self.assertTrue(all(st.is_empty for st in meta2.face_states))
        self.assertTrue(all(all(n is None for n in row) for _, _, row in faces2))

    def test_micro_absorb_cli_preserves_normals_and_meta(self):
        from tools.uv import uv_micro_absorb as MA
        src = _write(self.tmp, "micro_src.obj", _attr_obj())
        dst = os.path.join(self.tmp, "micro_dst.obj")
        rc = MA.main([src, "--out", dst])
        self.assertEqual(rc, 0)
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns), 3)
        self.assertTrue(all(len(row) == 3 for row in faces))
        self.assertEqual(meta.mtllibs, ("mtllib chars.mtl",))
        self.assertEqual(meta.face_states[1].usemtl, "usemtl Trim")

    def test_minimal_repair_cli_preserves_normals_and_meta(self):
        from tools.uv import uv_minimal_repair as MR
        src = _write(self.tmp, "mr_src.obj", _attr_obj())
        dst = os.path.join(self.tmp, "mr_dst.obj")
        rc = MR.main([src, "--out", dst, "--res", "512"])
        self.assertIn(rc, (0, 1, 2))
        self.assertTrue(os.path.isfile(dst))
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns), 3)
        self.assertTrue(all(len(row) == 3 for row in faces))
        self.assertEqual(meta.face_states[0].usemtl, "usemtl Skin")
        self.assertEqual(meta.face_states[1].s, "s off")

    def test_auto_route_preserves_metadata_on_repair(self):
        from texgen import texgen_plan
        src = _write(self.tmp, "ar_src.obj", "\n".join([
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
        dst = os.path.join(self.tmp, "ar_dst.obj")
        dec = texgen_plan.decide_auto_route(src, out_path=dst, res=512)
        self.assertEqual(dec["status"], "accepted", dec)
        self.assertTrue(dec["normals_preserved"])
        self.assertTrue(dec["metadata_preserved"])
        _, _, vns, faces, meta = mesh_io.load_obj_vtn(dst, with_meta=True)
        self.assertEqual(len(vns), 4)
        self.assertTrue(all(len(row) == 3 for row in faces))
        self.assertEqual(meta.mtllibs, ("mtllib m.mtl",))
        self.assertEqual(meta.face_states[0], mesh_io.ObjFaceState(
            o="o Head", g="g Face", usemtl="usemtl Skin", s=None))


def _write(tmpdir, name, text):
    p = os.path.join(tmpdir, name)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


if __name__ == "__main__":
    unittest.main()