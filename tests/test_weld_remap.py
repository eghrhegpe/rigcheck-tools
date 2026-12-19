# -*- coding: utf-8 -*-
"""test_weld_remap.py — 证明 round4 量化焊与距离焊不是同一口径。

关键反例：两点距离 < 0.0001，但坐标跨越 round4 的量化格边界，
`round4_remap` 判两个、`distance_remap` 判一个。生产工具必须走前者。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mesh.mesh_weld_remap import distance_remap, round4_remap, round4_remap_obj  # noqa: E402

BODY = Path(__file__).resolve().parent.parent / ".work/trials/t3_shells/fanai_私服/body.obj"


class TestWeldRemap(unittest.TestCase):
    def test_shared_readers_keep_index_and_axis_conventions(self):
        from core import mesh_io
        import rigcheck_util
        self.assertIs(rigcheck_util.load_obj_faces, mesh_io.load_obj_faces)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "small.obj"
            path.write_text("mtllib m.mtl\nv 1 2 3\nv 0 0 1\nv 1 2 3\n"
                            "vt 0 1\nvn 0 1 0\nf 1/1/1 2 3\n", encoding="utf-8")
            nv, coords, faces, remap, count, meta = mesh_io.load_obj_faces(path, True)
            self.assertEqual((nv, faces, count, meta), (3, [[1, 2, 3]], 2, (1, 1, "m.mtl")))
            self.assertEqual(remap, {1: 1, 2: 2, 3: 1})
            self.assertEqual(round4_remap_obj(path), (nv, remap, count))
            self.assertEqual(round4_remap(zip(*coords)), ([0, 1, 0], 2))
            verts, triangles = mesh_io.load_probe_obj(path)
            self.assertEqual(verts[0], (1, -3, 2))
            self.assertEqual(triangles, [[0, 1, 2]])
            self.assertEqual(mesh_io.load_probe_obj(path, False)[0][0], (1, 2, 3))

    def test_round4_vs_distance_on_quantization_boundary(self):
        # 距离 2e-6 << 0.0001，但 round4 键分别是 0.0000 / 0.0001
        verts = [(0.000049, 0.0, 0.0), (0.000051, 0.0, 0.0)]
        self.assertEqual(round4_remap(verts)[1], 2)
        self.assertEqual(distance_remap(verts, 0.0001)[1], 1)

        # 另一侧边界：0.0001 / 0.0002
        verts = [(0.000149, 0.0, 0.0), (0.000151, 0.0, 0.0)]
        self.assertEqual(round4_remap(verts)[1], 2)
        self.assertEqual(distance_remap(verts, 0.0001)[1], 1)

        # 用户指出的中间距离 0.00005：仍在距离焊阈值内，但跨 round4 格
        verts = [(0.00012, 0.0, 0.0), (0.00017, 0.0, 0.0)]
        self.assertEqual(round4_remap(verts)[1], 2)
        self.assertEqual(distance_remap(verts, 0.0001)[1], 1)

    def test_same_cell_and_exact_distance(self):
        verts = [(0.00011, 0.0, 0.0), (0.00012, 0.0, 0.0)]
        self.assertEqual(round4_remap(verts)[1], 1)
        self.assertEqual(distance_remap(verts, 0.0001)[1], 1)

        # 距离恰好等于 tol：距离焊按 <= 合并；round4 仍看格
        verts = [(0.0, 0.0, 0.0), (0.0001, 0.0, 0.0)]
        self.assertEqual(round4_remap(verts)[1], 2)
        self.assertEqual(distance_remap(verts, 0.0001)[1], 1)

    def test_obj_reader(self):
        with tempfile.NamedTemporaryFile("w", suffix=".obj", delete=False) as f:
            f.write("v 0.000049 0 0\nv 0.000051 0 0\nv 0.00011 0 0\nv 0.00012 0 0\nv 0.00021 0 0\n")
            path = f.name
        try:
            n, remap, count = round4_remap_obj(path)
            self.assertEqual(n, 5)
            self.assertEqual(count, 3)
            self.assertEqual(remap[2], 2)
            self.assertEqual(remap[3], 2)  # 1-based 3 与 4 同格 → 2
            self.assertEqual(remap[4], 2)
            self.assertEqual(remap[5], 5)
        finally:
            os.unlink(path)

    @unittest.skipUnless(BODY.exists(), "body 切片不在盘上")
    def test_body_known_counts(self):
        n, remap, count = round4_remap_obj(str(BODY))
        self.assertEqual((n, count), (14888, 10080))


if __name__ == "__main__":
    unittest.main(verbosity=2)
