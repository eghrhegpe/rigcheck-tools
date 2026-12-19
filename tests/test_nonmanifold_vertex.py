# -*- coding: utf-8 -*-
"""L0-06 非流形顶点检测的负控测试（`nonmanifold_vertex.py` + `core.topo.vertex_link_stats`）。

守五条，每条都是「反着写就会静默错」：

1. **闭合流形不误报**：立方体（6 个四边面）必须 0 缺陷。
2. **两个面扇只共一个顶点** → `DISCONNECTED_FAN`（边检查全绿，顶点是断的）。
3. **三张面共一条边** → 两端顶点 `BRANCHING_LINK`。这条是**面图判据必漏**的：
   过 v 的面两两共享那条边，面图成了三角环（每个面节点 degree=2），看着完全正常；
   真正的分叉出现在那根边的另一端。只有 link 图能看见。
4. **边界链 / 两三角共边都不算缺陷**（单面顶点、开口边是正常边界）。
5. **孤立顶点与「面自身退化」不冒充拓扑坏**：孤立点单列计数、verdict 仍 PASS；
   同一面里顶点重复只在 `dup_face_at_vertex` 记账。

跑法（本机无 pytest）：
    python _rigcheck/tests/test_nonmanifold_vertex.py
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
if str(TOOL) not in sys.path:
    sys.path.insert(0, str(TOOL))

from mesh import mesh_nonmanifold_vertex as NMV  # noqa: E402

CUBE_FACES = [
    [0, 1, 2, 3], [7, 6, 5, 4], [0, 4, 5, 1],
    [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0],
]


def run(nv, faces):
    return NMV.analyze_mesh(nv, faces, coords=[(0.0, 0.0, 0.0)] * int(nv))


class NonManifoldVertex(unittest.TestCase):
    def test_closed_cube_is_clean(self):
        r = run(8, CUBE_FACES)
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(r["measurements"]["nonmanifold_vertices"], 0)
        self.assertEqual(r["measurements"]["isolated_vertices"], 0)

    def test_two_fans_touching_at_one_vertex(self):
        # 两个三角面只在顶点 0 处相接：所有边都只被 1 个面用，边检查全绿
        r = run(5, [[0, 1, 2], [0, 3, 4]])
        m = r["measurements"]
        self.assertEqual(r["verdict"], "FAIL")
        self.assertEqual(m["disconnected_fan"], 1)
        self.assertEqual(m["branching_link"], 0)
        self.assertEqual(r["evidence"]["worst"][0]["vertex_id"], 0)
        self.assertEqual(r["evidence"]["worst"][0]["reason"], "DISCONNECTED_FAN")
        self.assertEqual(r["evidence"]["worst"][0]["link_components"], 2)

    def test_book_of_three_quads_on_one_edge(self):
        # 三张四边面共用边 (0,1)：面图会误判为「三角环、每面 degree=2」，link 图看得到分叉
        faces = [[0, 1, 2, 3], [0, 1, 4, 5], [0, 1, 6, 7]]
        r = run(8, faces)
        m = r["measurements"]
        self.assertEqual(m["branching_link"], 2, "共边两端点都该判分叉（面图判据漏这里）")
        self.assertEqual(m["branching_on_nonmanifold_edge"], 2,
                         "两个分叉点都由「≥3 面共边」解释，属 L0-05 同一事实")
        self.assertEqual(m["branching_off_edge"], 0)
        self.assertEqual(m["vertices_on_nonmanifold_edge"], 2)
        self.assertEqual(r["verdict"], "PASS",
                         "边诱发的分叉已由 MANIFOLD 行计过，这里不重复判缺陷")

    def test_boundary_chain_and_shared_edge_are_fine(self):
        # 单面顶点（开放链）+ 两三角共边（内部链）都是正常边界，不是缺陷
        r1 = run(3, [[0, 1, 2]])
        self.assertEqual(r1["verdict"], "PASS")
        r2 = run(4, [[0, 1, 2], [1, 0, 3]])
        self.assertEqual(r2["verdict"], "PASS")
        self.assertEqual(r2["measurements"]["nonmanifold_vertices"], 0)

    def test_isolated_and_degenerate_do_not_fake_defects(self):
        # 顶点 3/4 没有任何面；顶点 0 的第一张面自身退化（0,0,1）
        r = run(5, [[0, 0, 1], [0, 1, 2]])
        m = r["measurements"]
        self.assertEqual(r["verdict"], "PASS")
        self.assertEqual(m["isolated_vertices"], 2)
        self.assertGreaterEqual(m["dup_face_at_vertex"], 1)
        self.assertEqual(m["nonmanifold_vertices"], 0)

    def test_empty_mesh_is_unverified_not_pass(self):
        r = NMV.analyze_mesh(0, [], coords=[])
        self.assertEqual(r["status"], "EMPTY_MESH")
        self.assertEqual(r["verdict"], "UNVERIFIED", "没测成不等于通过（矩阵四态）")

    def test_cli_writes_json_with_fingerprint(self):
        tmp = Path(tempfile.mkdtemp(prefix="nmv_"))
        obj = tmp / "bowtie.obj"
        obj.write_text(
            "v 0 0 0\nv 1 0 0\nv 0 1 0\nv -1 0 0\nv 0 -1 0\n"
            "f 1 2 3\nf 1 4 5\n", encoding="utf-8")
        out = tmp / "nmv.json"
        rc = NMV.main([str(obj), "--json", str(out)])
        self.assertEqual(rc, 0)
        d = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(d["detector_id"], "L0-06_NONMANIFOLD_VERTEX")
        self.assertEqual(d["revision"], "nmv_v1")
        self.assertEqual(d["verdict"], "FAIL")
        self.assertEqual(len(d["src_sha16"]), 16)
        self.assertEqual(d["evidence"]["worst"][0]["vertex_id"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)