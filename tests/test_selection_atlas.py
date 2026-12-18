# -*- coding: utf-8 -*-
"""selection_atlas 纯计算 + CLI 冒烟：图可以慢慢调，口径先钉死。

负控重点（2026-12-18）：
  · 逐多边形深度取 max 而不是覆盖/累加（同一面多对证据只留最深）；
  · 三角→多边形映射用 `core.si_geom.load_obj_tris` 同序，不自己再写一套扇化；
  · UV 岛必须按 (v, vt) 边连通判（只共顶点不算同岛）；
  · 可见性：立方体外表面至少一方向可见、内部小片全方向不可见；
  · 深穿簇：同一处相邻证据合并成 1 簇，隔开的另算 1 簇；
  · CLI 端到端：6 张图 + atlas_summary.json 落盘，rc=0；缺文件 rc=2。
"""
import os
import sys
import tempfile
import unittest

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_RIG = os.path.dirname(_HERE)
sys.path.insert(0, _RIG)
import selection_atlas as SA  # noqa: E402


def _write(text, name="t.obj"):
    d = tempfile.mkdtemp()
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


CUBE = """v -1 -1 -1
v 1 -1 -1
v 1 1 -1
v -1 1 -1
v -1 -1 1
v 1 -1 1
v 1 1 1
v -1 1 1
v -0.2 -0.2 0
v 0.2 -0.2 0
v 0.2 0.2 0
v -0.2 0.2 0
f 1 4 3 2
f 5 6 7 8
f 1 2 6 5
f 3 4 8 7
f 2 3 7 6
f 4 1 5 8
f 9 10 11 12
"""

CROSS = """v -0.05 -0.05 0.05
v 0.05 -0.05 0.05
v 0.05 0.05 0.05
v -0.05 0.05 0.05
v 0 -0.05 0.0
v 0 -0.05 0.1
v 0 0.05 0.1
v 0 0.05 0.0
f 1 2 3 4
f 5 6 7 8
"""


class CoreTest(unittest.TestCase):
    def test_vertex_components_two_islands(self):
        faces = [[0, 1, 2], [3, 4, 5], [6, 1, 7]]  # 第三面与第一面共享顶点 1
        comp = SA.vertex_components(8, faces)
        self.assertEqual(len(set(comp.tolist())), 2)
        self.assertEqual(comp[0], comp[1])
        self.assertEqual(comp[3], comp[4])
        self.assertEqual(comp[0], comp[6])

    def test_uv_islands_shared_vt_edge_only(self):
        # 两面共享边 (0,1)，vt 也相同 → 1 岛
        F = [([0, 1, 2], [0, 1, 2]), ([1, 0, 3], [1, 0, 3])]
        isl = SA.uv_islands(F)
        self.assertEqual(len(set(isl.tolist())), 1)
        # 共享 (0,1) 但 vt 不同（对侧用了 4/5）→ 拆成 2 岛
        F2 = [([0, 1, 2], [0, 1, 2]), ([1, 0, 3], [5, 4, 3])]
        isl2 = SA.uv_islands(F2)
        self.assertEqual(len(set(isl2.tolist())), 2)
        # 只共顶点 (0)、不共边 → 2 岛
        F3 = [([0, 1, 2], [0, 1, 2]), ([0, 4, 5], [0, 4, 5])]
        self.assertEqual(len(set(SA.uv_islands(F3).tolist())), 2)

    def test_poly_depth_takes_max_per_polygon(self):
        t2p = np.array([0, 0, 1, 1])  # 两个四边面各 2 个三角
        ev = [
            {"face_a": 0, "face_b": 1, "depth": 0.004},  # 面 0 先到 4mm
            {"face_a": 1, "face_b": 1, "depth": 0.011},  # 同一面 0 再来 11mm → 取 max
            {"face_a": 2, "face_b": 3, "depth": 0.002},  # 面 1 独立 2mm，不被面 0 的 11 污染
            {"face_a": 0, "face_b": None, "depth": 0.9},  # 退化证据跳过
        ]
        pd, depths = SA.poly_depth_from_evidence(2, t2p, ev)
        np.testing.assert_allclose(pd, [11.0, 2.0])   # 取 max，不累加、不覆盖成更浅
        np.testing.assert_allclose(depths, [4.0, 11.0, 2.0])

    def test_depth_hist_bins(self):
        h = SA.depth_hist(np.array([0.0, 1.0, 3.0, 10.0, 30.0]))
        self.assertEqual(h["pairs"], 5)
        self.assertEqual(h["zero_contact"], 1)
        self.assertEqual(h["lt2"], 1)
        self.assertEqual(h["2_5"], 1)
        self.assertEqual(h["mid_5_20"], 1)
        self.assertEqual(h["ge20"], 1)
        self.assertEqual(h["deep_ge20"], 1)
        self.assertAlmostEqual(h["max_mm"], 30.0)
        self.assertAlmostEqual(h["p50_mm"], 3.0)

    def test_topology_warp_bowtie_planar(self):
        V_sq = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)
        st, cat = SA.compute_topology(V_sq, [[0, 1, 2, 3]])
        self.assertEqual(st["faces_quad"], 1)
        self.assertEqual((st["bowtie"], st["warp_gt90"], st["flipped"]), (0, 0, 0))
        self.assertEqual(st["verdict"], "PASS")
        self.assertEqual(int(cat[0]), 0)
        # 平面蝴蝶结：投影两条对边相交 → 扭面 + 折面
        V_bt = np.array([[0, 0, 0], [1, 1, 0], [1, 0, 0], [0, 1, 0]], float)
        st2, cat2 = SA.compute_topology(V_bt, [[0, 1, 2, 3]])
        self.assertEqual(st2["bowtie"], 1)
        self.assertEqual(st2["warp_gt90"], 1)
        self.assertEqual(st2["verdict"], "FAIL")
        self.assertEqual(int(cat2[0]), 5)  # 扭面优先级最高
        st3, _ = SA.compute_topology(V_bt, [[0, 1, 2, 3]])  # 重复调用结果稳定
        self.assertEqual(st3, st2)

    def test_visibility_cube_outer_vs_inner(self):
        from core import si_geom
        p = _write(CUBE)
        V, faces, tris, t2p = si_geom.load_obj_tris(p)
        # 面 0（底/后板）2 个三角 → 应可见；面 6（内部小方片）→ 应全方向不可见
        outer = [int(t) for t in np.where(t2p == 0)[0]]
        inner = [int(t) for t in np.where(t2p == 6)[0]]
        seen, _ = SA._visible_face_map(V, tris, outer + inner, dirs_n=8)
        self.assertTrue(all(seen[f] for f in outer), seen)
        self.assertFalse(any(seen[f] for f in inner), seen)

    def test_deep_clusters_merge_near_split_far(self):
        V = np.zeros((3, 3))
        V[:, 1] = [0.5, 0.5, 0.5]
        # 4 条证据：前两条相距 2mm → 同簇；第三条距 50mm → 另一簇；第四条再近前两条
        ev = [{"face_a": 0, "face_b": 1, "position": [0.0, 0.5, 0.0]},
              {"face_a": 1, "face_b": 2, "position": [0.002, 0.5, 0.0]},
              {"face_a": 2, "face_b": 0, "position": [0.05, 0.5, 0.0]},
              {"face_a": 0, "face_b": 1, "position": [0.0, 0.505, 0.0]}]
        depths = np.array([8.0, 12.0, 6.0, 9.0])
        seen = {0: True, 1: False, 2: True}
        cl = SA.compute_clusters(V, ev, depths, seen, "t", line_mm=5.0, radius_mm=10.0)
        self.assertEqual(len(cl), 2)
        big = max(cl, key=lambda c: c["pairs"])
        self.assertEqual(big["pairs"], 3)
        self.assertAlmostEqual(big["depth_max_mm"], 12.0)
        self.assertEqual(big["faces"], 3)
        self.assertAlmostEqual(big["seen_ratio"], round(2 / 3, 3))  # 面 0/2 可见、面 1 不可见
        self.assertTrue(big["visible"])
        # 深度线抬高到 10mm：只剩 1 条（12mm）→ 1 簇 1 对
        cl2 = SA.compute_clusters(V, ev, depths, seen, "t", line_mm=10.0, radius_mm=10.0)
        self.assertEqual(sum(c["pairs"] for c in cl2), 1)

    def test_deep_visibility_summary(self):
        ev = [{"face_a": 0, "face_b": 1}, {"face_a": 1, "face_b": 2}, {"face_a": 2, "face_b": 3}]
        depths = [30.0, 8.0, 30.0]
        seen = {0: True, 1: False, 2: False, 3: False}
        v = SA.deep_visibility_summary(ev, depths, seen, line_mm=5.0)
        self.assertEqual(v["ge_line"], {"pairs": 3, "visible": 1, "hidden": 2, "visible_ratio": 0.333})
        self.assertEqual(v["ge20"], {"pairs": 2, "visible": 1, "hidden": 1, "visible_ratio": 0.5})


class CliTest(unittest.TestCase):
    def test_analyze_crossing_quads_self_intersect(self):
        p = _write(CROSS)
        d = SA.analyze_model(p, "a", with_si=True, cluster_line_mm=0.5, dirs_n=8)
        self.assertIsNotNone(d["si"])
        self.assertGreaterEqual(d["si"]["pairs"], 1)
        self.assertGreater(d["si"]["max_mm"], 0.0)
        self.assertGreater(float(d["poly_depth"].max()), 0.0)
        self.assertIn("visibility", d["si"])
        self.assertIsInstance(d["clusters"], list)
        # --no-si 路径不能假装有 SI 读数
        d2 = SA.analyze_model(p, "a", with_si=False)
        self.assertIsNone(d2["si"])
        self.assertIsNone(d2["poly_depth"])

    def test_cli_end_to_end_outputs(self):
        a = _write(CROSS, "va.obj")
        b = _write(CUBE, "vb.obj")
        out = tempfile.mkdtemp()
        rc = SA.main([a, b, "--out", out, "--labels", "va,vb", "--cluster-line-mm", "0.5"])
        self.assertEqual(rc, 0)
        for name in ("atlas_00_overview.png", "atlas_01_self_intersect_depth.png",
                     "atlas_01b_self_intersect_zoom.png", "atlas_02_topology_defects.png",
                     "atlas_03_components.png", "atlas_04_uv_hotspot.png",
                     "atlas_05_deep_clusters_visibility.png", "atlas_summary.json"):
            self.assertTrue(os.path.isfile(os.path.join(out, name)), name)
        import json
        sm = json.load(open(os.path.join(out, "atlas_summary.json"), encoding="utf-8"))
        self.assertEqual(set(sm.keys()), {"va", "vb"})
        self.assertIn("topo", sm["va"])
        self.assertIn("si", sm["vb"])
        self.assertIsNone(sm["va"]["uv"])  # 没给 --uv-dir 不能伪造 UV 读数

    def test_cli_missing_model_rc2(self):
        out = tempfile.mkdtemp()
        rc = SA.main(["/nonexistent/a.obj", "/nonexistent/b.obj", "--out", out])
        self.assertEqual(rc, 2)
        rc = SA.main([_write(CROSS), "--out", out])  # 单版也不该出图
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
