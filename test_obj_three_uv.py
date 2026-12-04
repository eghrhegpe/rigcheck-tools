"""test_obj_three_uv — obj_three 带出 UV 与逐顶点 texel density 的契约（2026-12-04）。

背景：白模 3D 的 three 渲染器此前只吃几何 JSON，uvs 恒空 → 看不到 UV 分布。
本测试钉住三态：有 vt 的 OBJ 出 uvs + uv_density；无 vt 的 OBJ 安静留空；GLB 也留空。
密度用逐三角形 UV面积/3D面积（非壳级 density_rel_median——后者存量 58/65=1.00 看不出拉伸）。
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()   # docs/143 修复 #6
import obj_three  # noqa: E402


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

    def test_glb_has_empty_uv_and_density(self):
        # 不依赖真实 GLB：uv_per_vertex 按扩展名分派，.glb 直接返回空（不解析文件）
        uvs, density, meta = obj_three.uv_per_vertex("fake.glb", 4, [], ([], [], []))
        self.assertEqual(uvs, [])
        self.assertEqual(density, [])
        self.assertEqual(meta, {"reason": "glb-no-uv"})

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
