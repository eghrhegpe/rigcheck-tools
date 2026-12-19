"""test_obj_three_uv — obj_three 带出 UV 与逐顶点 texel density 的契约（2026-12-04）。

背景：白模 3D 的 three 渲染器此前只吃几何 JSON，uvs 恒空 → 看不到 UV 分布。
本测试钉住三态：有 vt 的 OBJ 出 uvs + uv_density；无 vt 的 OBJ 安静留空；GLB 也留空。
密度用逐三角形 UV面积/3D面积（非壳级 density_rel_median——后者存量 58/65=1.00 看不出拉伸）。
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()   # docs/143 修复 #6
from tools.part import obj_three  # noqa: E402


def _write_obj(path, with_vt=True):
    """最小四边形：4 顶点 2 三角面，UV 覆盖 [0,1]²。"""
    lines = [
        "# test quad",
        "v 0 0 0", "v 1 0 0", "v 1 1 0", "v 0 1 0",
    ]
    if with_vt:
        lines += ["vt 0 0", "vt 1 0", "vt 1 1", "vt 0 1"]
    lines += [
        "f 1/1/1 2/2/1 3/3/1" if with_vt else "f 1 2 3",
        "f 1/1/1 3/3/1 4/4/1" if with_vt else "f 1 3 4",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _write_glb(path, with_uv=True):
    """最小单三角 GLB（无外部依赖）：3 顶点 POSITION + 可选 TEXCOORD_0。"""
    import struct
    pos = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    uvb = struct.pack("<6f", 0, 0, 1, 0, 0, 1) if with_uv else b""
    idx = struct.pack("<3H", 0, 1, 2)
    binb = pos + uvb + idx
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": 36, "target": 34962}]
    accs = [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}]
    attrs = {"POSITION": 0}
    if with_uv:
        views.append({"buffer": 0, "byteOffset": 36, "byteLength": 24, "target": 34962})
        accs.append({"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"})
        attrs["TEXCOORD_0"] = 1
    views.append({"buffer": 0, "byteOffset": len(pos) + len(uvb), "byteLength": 6, "target": 34963})
    accs.append({"bufferView": len(views) - 1, "componentType": 5123, "count": 3, "type": "SCALAR"})
    js = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
          "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": attrs, "indices": len(accs) - 1}]}],
          "buffers": [{"byteLength": len(binb)}], "bufferViews": views, "accessors": accs}
    jb = json.dumps(js, ensure_ascii=False).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    binb += b"\0" * ((4 - len(binb) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(binb)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A) + jb)
        f.write(struct.pack("<II", len(binb), 0x004E4942) + binb)


class TestObjThreeUV(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.obj = os.path.join(self.td.name, "quad.obj")
        _write_obj(self.obj, with_vt=True)

    def tearDown(self):
        self.td.cleanup()

    def test_obj_with_vt_has_per_vertex_uv_and_density(self):
        r = obj_three.build(self.obj, parts_override=None)
        self.assertNotIn("error", r)
        n = r["n_verts"]
        self.assertEqual(len(r["uvs"]), n)
        self.assertEqual(len(r["uv_density"]), n)
        self.assertGreater(r["uv_meta"].get("n_vt", 0), 0)
        self.assertGreater(r["uv_meta"].get("n_face_uv", 0), 0)
        # 两个三角形 UV 面积/3D 面积相等 → 密度恒 0.5（中位），不出现 NaN/越界
        for d in r["uv_density"]:
            self.assertIsInstance(d, float)
            self.assertTrue(0.0 <= d <= 1.0)
        # UV 坐标落在 [0,1]²
        for u, v in r["uvs"]:
            self.assertTrue(0.0 <= u <= 1.0 and 0.0 <= v <= 1.0)

    def test_obj_without_vt_has_empty_uv_and_density(self):
        path = os.path.join(self.td.name, "novt.obj")
        _write_obj(path, with_vt=False)
        r = obj_three.build(path, parts_override=None)
        self.assertNotIn("error", r)
        self.assertEqual(r["uvs"], [])
        self.assertEqual(r["uv_density"], [])
        self.assertEqual(r["uv_meta"].get("reason"), "no-vt-or-face-mismatch")

    def test_glb_with_uv_has_per_vertex_density(self):
        """12-04 P1-B：GLB 的 TEXCOORD_0 与 OBJ 的 vt 同口径出数（此前直接空）。"""
        path = os.path.join(self.td.name, "with_uv.glb")
        _write_glb(path, with_uv=True)
        uvs, density, meta = obj_three.uv_per_vertex(path, 3, [[1, 2, 3]], ([0, 1, 0], [0, 0, 1], [0, 0, 0]))
        self.assertEqual(len(uvs), 3)
        self.assertEqual(len(density), 3)
        self.assertEqual(meta.get("source"), "glb-TEXCOORD_0")

    def test_glb_without_uv_stays_empty(self):
        """无 TEXCOORD_0 的 GLB 安静留空，不拿零 UV 冒充有效读数。"""
        path = os.path.join(self.td.name, "no_uv.glb")
        _write_glb(path, with_uv=False)
        uvs, density, meta = obj_three.uv_per_vertex(path, 3, [[1, 2, 3]], ([0, 1, 0], [0, 0, 1], [0, 0, 0]))
        self.assertEqual(uvs, [])
        self.assertEqual(density, [])
        self.assertEqual(meta.get("reason"), "glb-no-TEXCOORD_0")

    def test_real_glb_matches_obj_layout(self):
        """真件对拍：同一交付的 GLB/OBJ 密度中位接近（同源 UV，焊后顶点数不同）。"""
        base = os.path.join(HERE, "..", "rigcheck-assets", "千恋万花-朝武芳乃", "私服",
                            "生成源（tripo3d-p2）", "智能UV")
        g = os.path.join(base, "朝武芳乃-私服-v4-uv.glb")
        o = os.path.join(base, "朝武芳乃-私服-v4-uv.obj")
        if not (os.path.isfile(g) and os.path.isfile(o)):
            self.skipTest("真件不在盘（数据仓独立）")
        dg, do = obj_three.build(g), obj_three.build(o)
        self.assertEqual(len(dg["uvs"]), dg["n_verts"])
        self.assertEqual(len(dg["uv_density"]), dg["n_verts"])
        self.assertLess(abs(dg["uv_meta"]["ratio_med"] - do["uv_meta"]["ratio_med"]), 0.1)

    def test_density_differs_for_unequal_uv_patches(self):
        """两个三角形 UV 面积差 4× → 密度应分叉（证明确实按三角形算，非恒中位）。"""
        path = os.path.join(self.td.name, "uneven.obj")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join([
                "v 0 0 0", "v 1 0 0", "v 1 1 0", "v 0 1 0",
                "vt 0 0", "vt 0.5 0", "vt 0.5 0.5", "vt 0 0.5",  # 小 UV 方块
                "vt 0 0", "vt 1 0", "vt 1 1", "vt 0 1",          # 大 UV 方块（重复坐标）
                "f 1/1/1 2/2/1 3/3/1",   # UV 面积小 → 密度低
                "f 1/5/1 3/7/1 4/8/1",   # UV 面积大 → 密度高
            ]) + "\n")
        r = obj_three.build(path, parts_override=None)
        self.assertNotIn("error", r)
        self.assertGreater(r["uv_meta"]["ratio_max"] / max(r["uv_meta"]["ratio_min"], 1e-9), 2)
        ds = r["uv_density"]
        self.assertGreater(max(ds) - min(ds), 0.1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
