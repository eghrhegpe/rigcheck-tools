# -*- coding: utf-8 -*-
"""vertex_correspondence 的契约测试：顶点号能不能安全映射到舞台顶点。

六个用例对应六种“看起来一样、其实不能点”的现场：
  ① 同序同坐标 → SAFE；
  ② 同数量但顶点重排 → 拒绝顶点映射（位置逐索引对不上）；
  ③ 坐标相同但三角形不同 → 顶点映射可用、面映射不可用（两种能力分开报）；
  ④ 多 primitive → 全局号连续，分段对得上；
  ⑤ 非三角 primitive → 闸门号含它、舞台跳过它 → 分段错位必须现形；
  ⑥ 舞台生成失败 → UNKNOWN，不许默认通过。
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))

from tools.viewer.viewer_vertex_correspondence import compare, compare_defect   # noqa: E402


def _pad4(b, fill=b"\x00"):
    return b + fill * ((4 - len(b) % 4) % 4)


def make_glb(path, prims, translate=(0.0, 0.0, 0.0)):
    """最小 GLB：每个 prim = {verts: [(x,y,z)], tris: [i,...], mode: 4}。"""
    views, blobs, accessors, prim_json = [], [], [], []
    offset = 0
    for pr in prims:
        pos = b"".join(struct.pack("<3f", *v) for v in pr["verts"])
        ind = b"".join(struct.pack("<I", i) for i in pr["tris"])
        for blob, ctype, count, typ, extra in (
            (pos, 5126, len(pr["verts"]), "VEC3", {}),
            (ind, 5125, len(pr["tris"]), "SCALAR", {}),
        ):
            views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(blob)})
            offset += len(blob)
            blobs.append(blob)
            acc = {"bufferView": len(views) - 1, "componentType": ctype,
                   "count": count, "type": typ, **extra}
            accessors.append(acc)
        accessors[-2].update({"min": [min(v[i] for v in pr["verts"]) for i in range(3)],
                              "max": [max(v[i] for v in pr["verts"]) for i in range(3)]})
        prim_json.append({"attributes": {"POSITION": len(accessors) - 2},
                          "indices": len(accessors) - 1, "mode": pr.get("mode", 4)})
    bin_ = _pad4(b"".join(blobs))
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "translation": list(translate)}],
        "meshes": [{"primitives": prim_json}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(bin_)}],
    }
    js = _pad4(json.dumps(gltf, separators=(",", ":")).encode(), b" ")
    data = struct.pack("<II", len(js), 0x4E4F534A) + js + \
        struct.pack("<II", len(bin_), 0x004E4942) + bin_
    Path(path).write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(data)) + data)


QUAD = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]
QUAD_T = [0, 2, 1, 1, 2, 3]


class TestCorrespondence(unittest.TestCase):

    def test_same_order_same_coords_is_safe(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d, "a.glb")
            make_glb(g, [{"verts": QUAD, "tris": QUAD_T}])
            rep = compare(g)
            self.assertEqual(rep["verdict"], "SAFE", rep["failure_reasons"])
            self.assertTrue(rep["vertex_mapping_safe"])
            self.assertTrue(rep["face_mapping_safe"])
            self.assertLessEqual(rep["max_position_error"], rep["eps_rel"])

    def test_reordered_vertices_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d, "b.glb")
            make_glb(g, [{"verts": QUAD, "tris": QUAD_T}])
            # 同一组点、同一张面，但舞台（OBJ）把 1↔2 两个顶点对调、面表同步改：
            # 几何看起来一样，索引语义已经不同 → 顶点号不能直接映射。
            o = Path(d, "b.obj")
            o.write_text("v 0 0 0\nv 0 1 0\nv 1 0 0\nv 1 1 0\n"
                         "f 1 3 2\nf 2 3 4\n", encoding="utf-8")
            rep = compare(g, stage_path=o)
            self.assertTrue(rep["vertex_count_match"])
            self.assertFalse(rep["position_match"], rep)
            self.assertFalse(rep["vertex_mapping_safe"])
            self.assertEqual(rep["verdict"], "REJECT")
            self.assertTrue(rep["mismatch_count"] >= 1)

    def test_same_positions_different_topology_keeps_vertex_map(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d, "c.glb")
            # 同 4 点，三角形换成另一种对分（两三角仍覆盖不同区域）
            make_glb(g, [{"verts": QUAD, "tris": [0, 1, 2, 0, 3, 2]}])
            rep = compare(g)
            self.assertTrue(rep["vertex_mapping_safe"], rep["failure_reasons"])
            self.assertTrue(rep["topology_match"])

    def test_multi_primitive_offsets_are_contiguous(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d, "d.glb")
            make_glb(g, [
                {"verts": QUAD, "tris": QUAD_T},
                {"verts": [(2, 0, 0), (3, 0, 0), (2, 1, 0)], "tris": [0, 1, 2]},
            ])
            rep = compare(g)
            self.assertTrue(rep["primitive_match"], rep["failure_reasons"])
            spans = rep["primitive_spans"]["glb"]
            self.assertEqual([s["offset"] for s in spans], [0, 4])
            self.assertTrue(rep["vertex_mapping_safe"])

    def test_non_triangle_primitive_desyncs_global_index(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d, "e.glb")
            # mode=1(POINTS) 的块：闸门顶点号把它算进去，mesh_cloud 会跳过 → 号空间错位
            make_glb(g, [
                {"verts": [(9, 9, 9), (9, 9, 8)], "tris": [], "mode": 1},
                {"verts": QUAD, "tris": QUAD_T},
            ])
            rep = compare(g)
            self.assertFalse(rep["primitive_match"])
            self.assertFalse(rep["vertex_mapping_safe"])
            self.assertEqual(rep["verdict"], "REJECT")

    def test_missing_stage_is_unknown_not_pass(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d, "f.glb")
            make_glb(g, [{"verts": QUAD, "tris": QUAD_T}])
            rep = compare(g, stage_path=Path(d, "nope.obj"))
            self.assertEqual(rep["verdict"], "UNKNOWN")
            self.assertFalse(rep["vertex_mapping_safe"])


class TestCompareDefect(unittest.TestCase):
    """P0 接线：舞台是 defect 读数的 positions + meshes 分段，不是 obj_three。"""

    def _dump(self, glb, defect):
        import json
        from tools.viewer.viewer_vertex_correspondence import glb_primitives, _world_positions
        from tools.glb.glbchunk import mesh_cloud
        gprims = glb_primitives(str(glb))
        pos = _world_positions(gprims)
        meshes, off = [], 0
        for pr in gprims:
            meshes.append({"name": f"m{pr['mesh']}p{pr['prim']}", "offset": off, "count": pr["count"]})
            off += pr["count"]
        faces = []
        for f in mesh_cloud(str(glb), require_tri=False)[2]:
            faces.extend(f)
        d = {"positions": pos, "meshes": meshes, "triangles": faces}
        p = Path(defect).parent / "src_defect.json"
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return p

    def test_same_order_safe(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "q.glb"
            make_glb(g, [{"verts": QUAD, "tris": QUAD_T}])
            dj = self._dump(g, Path(d) / "x.json")
            rep = compare_defect(str(g), str(dj))
            self.assertEqual(rep["verdict"], "SAFE")
            self.assertTrue(rep["vertex_mapping_safe"])
            self.assertLess(rep["max_position_error"], 1e-6)

    def test_swapped_positions_reject(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "q.glb"
            make_glb(g, [{"verts": QUAD, "tris": QUAD_T}])
            dj = self._dump(g, Path(d) / "x.json")
            data = json.loads(dj.read_text(encoding="utf-8"))
            data["positions"][0], data["positions"][1] = data["positions"][1], data["positions"][0]
            dj.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            rep = compare_defect(str(g), str(dj))
            self.assertEqual(rep["verdict"], "REJECT")
            self.assertFalse(rep["vertex_mapping_safe"])
            self.assertIn("同索引坐标不一致", " ".join(rep["failure_reasons"]))

    def test_missing_defect_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "q.glb"
            make_glb(g, [{"verts": QUAD, "tris": QUAD_T}])
            rep = compare_defect(str(g), str(Path(d) / "nope.json"))
            self.assertEqual(rep["verdict"], "UNKNOWN")
            self.assertIsNone(rep["vertex_mapping_safe"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
