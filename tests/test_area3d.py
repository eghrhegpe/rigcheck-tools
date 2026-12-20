"""test_area3d — UV 面积预算 three 视图的壳映射契约（2026-12-04 P1）。

背景：面积预算 PNG 是静态三视，颜色=壳 3D 面积份额。要换 three 实时旋转，
必须把「顶点 → 壳」喂给渲染器。obj_three 的 component 与 uv_area_budget 的 shell
虽同为 0.1mm 焊后连通块、数量也相同，但编号不同源（实测顶点匹配仅 18%），
直接借 component 上色会把颜色挂错壳。本测试钉住：
  1) 抽出的 shell_of_vertices 是 CLI 与 API 的唯一实现；
  2) vertex_shell_map 对简单几何给出正确壳号；
  3) 真实件的壳数与存量 area_budget JSON 一致（编号未漂移）。
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()   # docs/143 修复 #6：GBK 控制台下中文断言会抛
from tools.uv import uv_area_budget as ab  # noqa: E402


def _write_obj(path, quads=2):
    lines = ["# two disconnected quads"]
    for k in range(quads):
        base = k * 4
        for x, y in ((0, 0), (1, 0), (1, 1), (0, 1)):
            lines.append(f"v {base + x} {y} {k}")
        lines += ["vt 0 0", "vt 1 0", "vt 1 1", "vt 0 1"]
        a = base + 1
        lines += [f"f {a}/1/1 {a+1}/2/1 {a+2}/3/1", f"f {a}/1/1 {a+2}/3/1 {a+3}/4/1"]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


class TestArea3D(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.obj = os.path.join(self.td.name, "two_quads.obj")
        _write_obj(self.obj)

    def tearDown(self):
        self.td.cleanup()

    def test_shell_of_vertices_splits_disconnected(self):
        verts, vts, faces = ab.parse_obj(self.obj)
        import rigcheck_util
        n_v, _c, _fs, remap, _w = rigcheck_util.load_obj_faces(self.obj)
        vmap, n = ab.shell_of_vertices(faces, remap)
        self.assertEqual(n, 2)
        self.assertEqual(len(set(vmap.values())), 2)

    def test_vertex_shell_map_covers_every_vertex(self):
        vs, n_shell, n_v = ab.vertex_shell_map(self.obj)
        self.assertEqual(len(vs), n_v)
        self.assertEqual(n_shell, 2)
        self.assertEqual(set(vs), {0, 1})
        self.assertNotIn(-1, vs)

    def test_real_asset_shell_count_matches_archived_json(self):
        """真实件：新映射的壳数必须等于存量权威 JSON 的 totals.shells。"""
        obj = os.path.join(HERE, "..", "rigcheck-assets", "千恋万花-朝武芳乃", "私服",
                           "生成源（tripo3d-p2）", "智能UV", "朝武芳乃-私服-v4-uv.obj")
        js = os.path.join(HERE, "reports", "uv", "千恋万花-朝武芳乃", "area_budget_私服_20261203.json")
        if not (os.path.isfile(obj) and os.path.isfile(js)):
            self.skipTest("真实件或存量 area JSON 缺盘（数据仓不随工具仓走）")
        with open(js, encoding="utf-8") as f:
            d = json.load(f)
        _vs, n_shell, n_v = ab.vertex_shell_map(obj)
        self.assertEqual(n_shell, d["totals"]["shells"])
        self.assertEqual(n_v, d["totals"]["verts"])


if __name__ == "__main__":
    unittest.main()
