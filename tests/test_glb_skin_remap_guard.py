# -*- coding: utf-8 -*-
"""test_glb_skin_remap_guard.py — GLB 重映射的源件保护与格式校验（不跑 bpy / xatlas）。

2026-12-19（锐评整改 P0）：
  - 写入前就拒绝 --out == --glb（原件保护不是事后报警）；
  - 单网格单 primitive / 不支持特性（TANGENT、JOINTS_1、morph targets）一律 fail-closed，
    不再静默只处理 primitives[0] 或错用 materials[0]；
  - normalized 权重按分量位深解码，accessor 的 normalized 语义写出时保留。
"""
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.glb import glb_skin_remap as br


def _js(**prim_over):
    prim = {"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2,
                           "JOINTS_0": 3, "WEIGHTS_0": 4},
            "indices": 5, "material": 0}
    prim.update(prim_over)
    return {"meshes": [{"primitives": [prim]}],
            "materials": [{"name": "a"}, {"name": "b"}],
            "skins": [{"joints": [0, 1, 2]}]}


class TestOutGuard(unittest.TestCase):
    def test_same_path_refused(self):
        with self.assertRaises(ValueError):
            br.guard_out_path("/tmp/x/a.glb", "/tmp/x/a.glb")

    def test_same_path_via_dotdot_refused(self):
        with self.assertRaises(ValueError):
            br.guard_out_path("/tmp/x/a.glb", "/tmp/x/../x/a.glb")

    def test_different_path_ok(self):
        out = br.guard_out_path("/tmp/x/a.glb", "/tmp/x/b.glb")
        self.assertEqual(out, os.path.abspath("/tmp/x/b.glb"))

    def test_main_refuses_before_touching_input(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "a.glb")
        with open(p, "wb") as f:
            f.write(b"not-a-glb")           # 根本解析不了：若先 read_glb 会报别的错
        with self.assertRaises(ValueError) as cm:
            br.main(["--glb", p, "--out", p])
        self.assertIn("覆盖", str(cm.exception))
        with open(p, "rb") as f:
            self.assertEqual(f.read(), b"not-a-glb")


class TestScenePrim(unittest.TestCase):
    def test_single_prim_ok_and_material_by_index(self):
        js = _js(material=1)
        prim = br.scene_prim(js)
        self.assertEqual(prim["material"], 1)

    def test_multi_mesh_refused(self):
        js = _js()
        js["meshes"].append({"primitives": [dict(js["meshes"][0]["primitives"][0])]})
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_multi_primitive_refused(self):
        js = _js()
        js["meshes"][0]["primitives"].append(dict(js["meshes"][0]["primitives"][0]))
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_missing_weights_refused(self):
        js = _js()
        del js["meshes"][0]["primitives"][0]["attributes"]["WEIGHTS_0"]
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_tangent_refused(self):
        js = _js()
        js["meshes"][0]["primitives"][0]["attributes"]["TANGENT"] = 9
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_second_joint_set_refused(self):
        js = _js()
        js["meshes"][0]["primitives"][0]["attributes"]["JOINTS_1"] = 9
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_morph_targets_refused(self):
        js = _js(targets=[{"POSITION": 9}])
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_no_skins_refused(self):
        js = _js()
        del js["skins"]
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_material_index_out_of_range_refused(self):
        js = _js(material=5)
        with self.assertRaises(ValueError):
            br.scene_prim(js)


class TestFailClosedP0(unittest.TestCase):
    def test_sparse_accessor_refused(self):
        js = {"accessors": [{"componentType": 5126, "type": "VEC3", "count": 1,
                             "bufferView": 0,
                             "sparse": {"count": 1, "indices": {}, "values": {}}}],
              "bufferViews": [{"byteOffset": 0, "byteLength": 12}]}
        with self.assertRaises(ValueError):
            br.acc(js, b"\x00" * 12, 0)

    def test_accessor_without_buffer_view_refused(self):
        js = {"accessors": [{"componentType": 5126, "type": "VEC3", "count": 1}],
              "bufferViews": []}
        with self.assertRaises(ValueError):
            br.acc(js, b"", 0)

    def test_primitive_extensions_refused(self):
        js = _js(extensions={"KHR_draco_mesh_compression": {"bufferView": 0,
                                                           "attributes": {"POSITION": 0}}})
        with self.assertRaises(ValueError):
            br.scene_prim(js)

    def test_omitted_material_uses_default_not_material_zero(self):
        js = _js()
        del js["meshes"][0]["primitives"][0]["material"]
        prim = br.scene_prim(js)
        self.assertEqual(br.material_for_prim(js, prim), {})

    def test_explicit_material_index_resolved(self):
        js = _js(material=1)
        prim = br.scene_prim(js)
        self.assertEqual(br.material_for_prim(js, prim)["name"], "b")

    def test_texture_roles_include_occlusion_and_emissive(self):
        mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                        "metallicRoughnessTexture": {"index": 1}},
               "normalTexture": {"index": 2}, "occlusionTexture": {"index": 3},
               "emissiveTexture": {"index": 4}}
        roles = br.texture_roles(mat)
        self.assertEqual([r for r, _ in roles],
                         ["base", "mr", "normal", "occlusion", "emissive"])
        self.assertEqual([ref["index"] for _, ref in roles], [0, 1, 2, 3, 4])

    def test_texture_ref_nonzero_texcoord_refused(self):
        mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0, "texCoord": 1}}}
        with self.assertRaises(ValueError):
            br.texture_roles(mat)

    def test_texture_ref_transform_extension_refused(self):
        mat = {"normalTexture": {"index": 0,
                                 "extensions": {"KHR_texture_transform": {"scale": [2, 2]}}}}
        with self.assertRaises(ValueError):
            br.texture_roles(mat)

    def test_material_extension_texture_refused(self):
        mat = {"pbrMetallicRoughness": {},
               "extensions": {"KHR_materials_x": {"someTexture": {"index": 0}}}}
        with self.assertRaises(ValueError):
            br.texture_roles(mat)

    def test_texture_without_source_refused(self):
        js = {"textures": [{"extensions": {"KHR_texture_basisu": {"source": 0}}}],
              "images": [{}]}
        with self.assertRaises(ValueError):
            br.texture_source(js, {"index": 0})

    def test_default_out_path_uses_res_and_parent(self):
        self.assertEqual(br.default_out_path("/a/b/model.glb", 1024),
                         "/a/b/_repack_1024/lian_repack1024_rigged.glb")
        self.assertEqual(br.default_out_path("/a/b/model.glb", 2048),
                         "/a/b/_repack_2048/lian_repack2048_rigged.glb")

    def test_writer_creates_missing_parent_dir(self):
        d = tempfile.mkdtemp()
        out = os.path.join(d, "nested", "deep", "x.glb")
        js = {"bufferViews": [], "accessors": [], "buffers": [], "images": [], "textures": []}
        w = br.Writer(js, b"")
        w.write(out)
        self.assertTrue(os.path.isfile(out))
        js2, _ = br.read_glb(out)
        self.assertIn("buffers", js2)


class TestWeights(unittest.TestCase):
    def test_normalized_uint8_decoded(self):
        W = np.array([[255, 0, 0, 0], [128, 127, 0, 0]], dtype=np.uint8)
        out = br.decode_weights(W, {"normalized": True, "componentType": 5121})
        self.assertAlmostEqual(float(out[0, 0]), 1.0, places=6)
        self.assertAlmostEqual(float(out[1].sum()), 1.0, places=2)

    def test_float32_untouched(self):
        W = np.array([[0.25, 0.75, 0, 0]], dtype=np.float32)
        out = br.decode_weights(W, {"componentType": 5126})
        self.assertEqual(float(out.sum()), 1.0)

    def test_writer_preserves_normalized_flag(self):
        w = br.Writer({"bufferViews": [], "accessors": [], "buffers": []}, b"")
        i = w.add(np.array([[1, 2, 3]], dtype=np.uint8), normalized=True)
        self.assertTrue(w.js["accessors"][i].get("normalized"))
        j = w.add(np.array([1, 2], dtype=np.uint16))
        self.assertNotIn("normalized", w.js["accessors"][j])


if __name__ == "__main__":
    unittest.main(verbosity=2)
