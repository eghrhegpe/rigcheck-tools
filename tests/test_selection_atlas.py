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
from diagnostics.experiment import selection_atlas as SA  # noqa: E402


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
        t2p = [0, 1, 2]  # 三角→多边形：这里 1:1；面 1 映射到多边形 1
        cl = SA.compute_clusters(V, ev, depths, seen, "t", line_mm=5.0, radius_mm=10.0, t2p=t2p)
        self.assertEqual(len(cl), 2)
        big = max(cl, key=lambda c: c["pairs"])
        self.assertEqual(big["pairs"], 3)
        self.assertAlmostEqual(big["depth_max_mm"], 12.0)
        self.assertEqual(big["faces"], 3)
        self.assertAlmostEqual(big["seen_ratio"], round(2 / 3, 3))  # 面 0/2 可见、面 1 不可见
        self.assertTrue(big["visible"])
        # 簇级多边形索引：全量深穿面 + 仅可见子集（可直接按簇在 Blender 选区清理）
        self.assertEqual(big["polys"], [0, 1, 2])
        self.assertEqual(big["visible_polys"], [0, 2])
        # 不给 t2p 时退回空清单（不伪造面号）
        cl0 = SA.compute_clusters(V, ev, depths, seen, "t", line_mm=5.0, radius_mm=10.0)
        self.assertEqual(max(cl0, key=lambda c: c["pairs"])["polys"], [])
        # 深度线抬高到 10mm：只剩 1 条（12mm）→ 1 簇 1 对
        cl2 = SA.compute_clusters(V, ev, depths, seen, "t", line_mm=10.0, radius_mm=10.0)
        self.assertEqual(sum(c["pairs"] for c in cl2), 1)

    def test_structure_reuses_g1_pick_bands(self):
        from core import si_geom
        p = _write(CUBE)
        V, faces, _tris, _t2p = si_geom.load_obj_tris(p)
        comp = SA.compute_components(V, faces)
        st = SA.compute_structure(V, faces, comp["vcomp"], comp["fcomp"], comp["n_comp"])
        for k in ("H1_body_whole", "H2_foot_loose", "H3_hand_on_body", "skirt_loose"):
            self.assertIsInstance(st[k], bool)
        # 立方体只有 1 个连通件：四条件带里没有 ≥5 顶点 → 足/膝带主导件为 None、H1 不过；
        # 指尖在唯一件上 → H3 过（与 g1_pick._structure 同口径）
        self.assertEqual(set(st["band_comp"].keys()), {"foot", "knee", "skirt", "chest"})
        self.assertIsNone(st["band_comp"]["foot"])
        self.assertFalse(st["H1_body_whole"])
        self.assertTrue(st["H3_hand_on_body"])
        self.assertEqual(st["body_comp"], 0)

    def test_zone_profile_sums(self):
        # 4 个三角面各在一个高度：y=0.05 / 0.40 / 0.70 / 0.95
        V = [[0, 0.05, 0], [1, 0.05, 0], [0, 0.15, 0],
             [0, 0.35, 0], [1, 0.35, 0], [0, 0.45, 0],
             [0, 0.65, 0], [1, 0.65, 0], [0, 0.75, 0],
             [0, 0.90, 0], [1, 0.90, 0], [0, 1.00, 0]]
        V = np.asarray(V, float)
        faces = [[0, 1, 2], [3, 4, 5], [6, 7, 8], [9, 10, 11]]
        pd = np.array([0.0, 10.0, 0.0, 3.0])
        fcat = np.array([0, 3, 5, 0], dtype=np.int8)
        fisl = np.array([3.0, 4.0, 9.0, 9.0])
        z = SA.zone_profile(V, faces, pd, fcat, fisl, line_mm=5.0, n_bands=10)
        self.assertEqual(len(z), 10)
        self.assertEqual(sum(r["si_deep_polys"] for r in z), 1)   # 只有 10mm 那条过线（3mm 不算）
        self.assertEqual(sum(r["warp90"] for r in z), 2)          # fcat 3 与 5
        self.assertEqual(sum(r["bowtie"] for r in z), 1)
        self.assertEqual(sum(r["polys"] for r in z), 4)
        self.assertAlmostEqual(max(r["si_max_mm"] for r in z), 10.0)
        # --no-si 形态：深度为 None 时不能假装 0 面，须为 None
        z2 = SA.zone_profile(V, faces, None, fcat, None, line_mm=5.0, n_bands=10)
        self.assertTrue(all(r["si_deep_polys"] is None for r in z2))

    def test_deep_visibility_summary(self):
        ev = [{"face_a": 0, "face_b": 1}, {"face_a": 1, "face_b": 2}, {"face_a": 2, "face_b": 3}]
        depths = [30.0, 8.0, 30.0]
        seen = {0: True, 1: False, 2: False, 3: False}
        v = SA.deep_visibility_summary(ev, depths, seen, line_mm=5.0)
        self.assertEqual(v["ge_line"], {"pairs": 3, "visible": 1, "hidden": 2, "visible_ratio": 0.333})
        self.assertEqual(v["ge20"], {"pairs": 2, "visible": 1, "hidden": 1, "visible_ratio": 0.5})


    def test_spatial_diff_add_remove_match(self):
        # 基准有 2 个 ≥5mm 深穿面（y=0.2 与 y=0.8）；候选在 y=0.8 同处有一个、y=0.5 多出一个 → 共有1/新增1/移除1
        V = np.zeros((12, 3))
        V[1, 1] = 1.0
        F = [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 10, 11]]
        ref_d = {"V": V, "F": F, "poly_depth": np.array([10.0, 10.0, 0.0]),
                 "si": {"pairs": 10, "deep_ge20": 0, "max_mm": 10.0}}
        cand_d = {"V": V, "F": F, "poly_depth": np.array([8.0, 0.0, 12.0]),
                  "si": {"pairs": 8, "deep_ge20": 0, "max_mm": 12.0}}
        # 手工指定面心以控制空间位置：poly 0 ref@(0,0.2,0) cand@(0,0.8,0) 远；poly 1 ref@(0,0.8,0) cand 无；poly 2 cand@(0,0.5,0) 远
        cen_ref = {0: np.array([0, 0.2, 0.0]) * 1000, 1: np.array([0, 0.8, 0.0]) * 1000}
        cen_cand = {0: np.array([0, 0.8, 0.0]) * 1000, 2: np.array([0, 0.5, 0.0]) * 1000}
        _orig = SA._deep_centroids
        try:
            SA._deep_centroids = lambda d, line_mm: (
                (lambda idx: (idx, np.array([(cen_ref if d is ref_d else cen_cand)[i] for i in idx])))(
                    np.where(d["poly_depth"] >= line_mm)[0]))
            df = SA.spatial_diff(ref_d, cand_d, line_mm=5.0, match_mm=15.0)
        finally:
            SA._deep_centroids = _orig
        self.assertEqual(df["ref_deep"], 2)
        self.assertEqual(df["cand_deep"], 2)
        self.assertEqual((df["matched"], df["added"], df["removed"]), (1, 1, 1))
        self.assertEqual(df["delta_pairs"], -2)
        self.assertAlmostEqual(df["delta_max_mm"], 2.0)
        self.assertEqual(int(df["cand_cat"][0]), 1)   # 同处 → 共有
        self.assertEqual(int(df["cand_cat"][2]), 2)   # 新增
        self.assertEqual(int(df["cand_cat"][1]), 0)   # 候选无
        # 新增带在 y≈0.5（band 5），移除带在 y≈0.2（band 2）
        self.assertEqual(max(df["added_bands"], key=lambda x: x[1])[1], 1)
        self.assertTrue(df["added_bands"][5][1] == 1)
        self.assertTrue(df["removed_bands"][2][1] == 1)
        # --no-si 形态（poly_depth=None）不能假装无差异，须返回 None
        self.assertIsNone(SA.spatial_diff({"V": V, "F": F, "poly_depth": None}, cand_d, line_mm=5.0))

    def test_rank_models_winners_and_pareto(self):
        def mk(max_mm, ge20, p90, bow, fl, ncomp, uv):
            d = {"si": {"max_mm": max_mm, "deep_ge20": ge20, "p90_mm": p90},
                 "topo": {"bowtie": bow, "flipped": fl}, "n_comp": ncomp}
            d["uv"] = None if uv is None else {"islands": uv}
            return d
        data = {"a": mk(20.0, 0, 5.0, 10, 0, 50, 100),
                "b": mk(15.0, 0, 4.0, 20, 5, 60, 90),
                "c": mk(25.0, 2, 6.0, 30, 10, 80, 120)}
        rk = SA.rank_models(data, ["a", "b", "c"])
        # a 赢 topo/件/UV，b 赢深度 → a 与 b 互不支配，都进前沿；c 全面输给 a → 出前沿
        self.assertEqual(rk["winners"]["si_max_mm"], ["b"])
        self.assertEqual(rk["winners"]["si_p90_mm"], ["b"])
        self.assertEqual(rk["winners"]["topo_bad"], ["a"])
        self.assertEqual(rk["pareto"], ["a", "b"])
        # 再加 d：与 a 完全相同的深度/topo，但连通件 60>50（其余持平）→ 被 a 支配，不进前沿
        data3 = dict(data)
        data3["d"] = mk(20.0, 0, 5.0, 10, 0, 60, 100)
        rk3 = SA.rank_models(data3, ["a", "b", "c", "d"])
        self.assertEqual(rk3["pareto"], ["a", "b"])
        # 任一项缺 UV（None）→ 该指标整列不进排名，不能拿 None 比大小
        data2 = dict(data)
        data2["a"] = mk(20.0, 0, 5.0, 10, 0, 50, None)
        rk2 = SA.rank_models(data2, ["a", "b", "c"])
        self.assertNotIn("uv_islands", [m["key"] for m in rk2["metrics"]])


    def test_recommend_model_blocker_dominance_and_residual(self):
        def mk(lab, max_mm, ge20, bow, fl, ncomp, uv, h1=False, h3=True, skirt=True):
            return {"si": {"max_mm": max_mm, "deep_ge20": ge20, "p90_mm": round(max_mm / 4, 2)},
                    "topo": {"bowtie": bow, "flipped": fl}, "n_comp": ncomp,
                    "uv": None if uv is None else {"islands": uv},
                    "structure": {"H1_body_whole": h1, "H2_foot_loose": True,
                                  "H3_hand_on_body": h3, "skirt_loose": skirt},
                    "clusters": [
                        {"cid": f"{lab}-C1", "depth_max_mm": max_mm, "pairs": 3, "faces": 5, "band": "胸/肩袖",
                         "seen_ratio": 0.8, "visible": True, "y_norm": [0.4, 0.5]},
                        {"cid": f"{lab}-C2", "depth_max_mm": round(max_mm - 2, 2), "pairs": 2, "faces": 4,
                         "band": "头/发饰", "seen_ratio": 0.1, "visible": False, "y_norm": [0.8, 0.9]}]}
        data = {"v1": mk("v1", 45.0, 7, 23, 16, 55, 2694, skirt=False),
                "v2": mk("v2", 19.0, 0, 87, 52, 80, 2741),
                "v3": mk("v3", 18.0, 0, 45, 43, 100, 3225),
                "v4": mk("v4", 17.9, 0, 23, 25, 60, 2534)}
        rk = SA.rank_models(data, ["v1", "v2", "v3", "v4"])
        rec = SA.recommend_model(data, ["v1", "v2", "v3", "v4"], ranking=rk, line_mm=5.0)
        self.assertEqual(rec["label"], "v4")                     # 前沿中支配 2 版且无 ≥20mm 阻断
        self.assertEqual(set(rec["frontier"]), {"v1", "v4"})
        self.assertEqual(set(rec["dominates"]), {"v2", "v3"})
        self.assertEqual(rec["blockers"]["v1"], 7)
        self.assertEqual(rec["blockers"]["v4"], 0)
        self.assertIn("裙独立", rec["hard_fail"]["v1"])
        self.assertNotIn("裙独立", rec["hard_fail"]["v4"])
        self.assertIn("H1 身体整", rec["hard_fail"]["v4"])
        # 残留可见簇只取可见的，按深度降序；隐藏簇只计数不列清理表
        self.assertEqual([c["cid"] for c in rec["residual_visible"]], ["v4-C1"])
        self.assertEqual(rec["residual_visible"][0]["faces"], 5)
        self.assertGreaterEqual(len(rec["basis"]), 2)
        # --no-si 形态：si=None 不得崩，blockers 记 None
        d2 = {"va": {"si": None, "topo": {"bowtie": 1, "flipped": 0}, "n_comp": 3, "uv": None,
                     "structure": {"H1_body_whole": True, "H2_foot_loose": True,
                                   "H3_hand_on_body": True, "skirt_loose": True}, "clusters": []},
              "vb": {"si": None, "topo": {"bowtie": 5, "flipped": 1}, "n_comp": 4, "uv": None,
                     "structure": {"H1_body_whole": True, "H2_foot_loose": True,
                                   "H3_hand_on_body": True, "skirt_loose": True}, "clusters": []}}
        rec2 = SA.recommend_model(d2, ["va", "vb"], line_mm=5.0)
        self.assertEqual(rec2["label"], "va")
        self.assertIsNone(rec2["blockers"]["va"])
        self.assertEqual(rec2["residual_visible"], [])


    def test_faces_index_sorted_and_nosi(self):
        import json
        out = tempfile.mkdtemp()
        F = [[0, 1, 2], [1, 2, 0], [2, 0, 1]]
        d = {"V": np.zeros((3, 3)), "F": F, "poly_depth": np.array([4.0, 25.0, 12.0]),
             "visible_polys": [1],
             "clusters": [{"cid": "a-C1", "depth_max_mm": 25.0, "pairs": 2, "center_mm": [0, 0, 0],
                           "visible": True, "band": "胸/肩袖", "seen_ratio": 0.75,
                           "y_norm": [0.4, 0.5], "polys": [1, 2], "visible_polys": [1]}]}
        dst = SA.write_faces_index({"a": d, "b": {"V": np.zeros((3, 3)), "F": F, "poly_depth": None}},
                                   ["a", "b"], out, line_mm=5.0)
        with open(dst, encoding="utf-8") as fh:
            af = json.load(fh)
        # 按深度降序、4mm 不过线；≥20mm 单列
        self.assertEqual(af["a"]["deep_ge_line"], [[1, 25.0], [2, 12.0]])
        self.assertEqual(af["a"]["deep_ge20"], [[1, 25.0]])
        self.assertEqual(af["a"]["clusters"][0]["cid"], "a-C1")
        self.assertEqual(af["a"]["clusters"][0]["seen_ratio"], 0.75)   # 簇元数据带可见性，供清理排序
        self.assertEqual(af["a"]["clusters"][0]["y_norm"], [0.4, 0.5])
        self.assertEqual(af["a"]["clusters"][0]["polys"], [1, 2])          # 簇→多边形索引
        self.assertEqual(af["a"]["clusters"][0]["visible_polys"], [1])     # 簇内可见面
        self.assertEqual(af["a"]["visible_deep"], [[1, 25.0]])          # 可见深穿子集（面级）
        self.assertEqual(af["a"]["n_visible_deep"], 1)
        # --no-si 不能伪造空清单，须显式 None
        self.assertIsNone(af["b"])


    def test_map_points_to_polys_and_xcheck_synthetic(self):
        # 两个分离的四边面；点取各自三角面心 → 映射回对应多边形；远处点 → -1
        V = np.array([[0, 0, 0], [0.01, 0, 0], [0.01, 0.01, 0], [0, 0.01, 0],
                      [0.05, 0, 0], [0.06, 0, 0], [0.06, 0.01, 0], [0.05, 0.01, 0]], float)
        F = [[0, 1, 2, 3], [4, 5, 6, 7]]
        cs, owner = SA._tri_centroids_mm(V, F)
        self.assertEqual(len(cs), 4)
        self.assertEqual(list(owner), [0, 0, 1, 1])
        pts = np.vstack([cs[0] + [0.2, 0, 0], cs[2] + [0, 0.2, 0], [5000.0, 5000.0, 5000.0]])
        got = SA._map_points_to_polys(pts, V, F, tol_mm=2.0)
        self.assertEqual(list(got), [0, 1, -1])
        self.assertEqual(len(SA._map_points_to_polys(np.zeros((0, 3)), V, F)), 0)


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
        rc = SA.main([a, b, "--out", out, "--labels", "va,vb", "--cluster-line-mm", "0.5",
                      "--title", "夹具资产", "--ref", "vb"])
        self.assertEqual(rc, 0)
        for name in ("atlas_00_overview.png", "atlas_01_self_intersect_depth.png",
                     "atlas_01b_self_intersect_zoom.png", "atlas_02_topology_defects.png",
                     "atlas_03_components.png", "atlas_04_uv_hotspot.png",
                     "atlas_05_deep_clusters_visibility.png", "atlas_06_zone_matrix.png",
                     "atlas_07_diff_vs_ref.png", "atlas_summary.json", "atlas_ranking.json",
                     "atlas_faces.json", "atlas_report.md"):
            self.assertTrue(os.path.isfile(os.path.join(out, name)), name)
        import json
        with open(os.path.join(out, "atlas_summary.json"), encoding="utf-8") as fh:
            sm = json.load(fh)
        self.assertEqual(set(sm.keys()), {"va", "vb"})
        self.assertIn("topo", sm["va"])
        self.assertIn("structure", sm["va"])
        self.assertEqual(len(sm["va"]["zones"]), 10)
        # 文字摘要：标题带 --title，含两版与硬裁/图索引段，未提供 UV 不许编 UV 数字
        with open(os.path.join(out, "atlas_report.md"), encoding="utf-8") as fh:
            rep = fh.read()
        self.assertIn("# 夹具资产 · 选版冲突定位摘要", rep)
        self.assertIn("## 4. P0 结构硬裁", rep)
        self.assertIn("### 0.1 维度排名与帕累托前沿", rep)
        self.assertIn("### 0.2 自动建议", rep)
        self.assertIn("### 2b 与基准 **vb** 的空间差异", rep)
        self.assertIn("### 8.1 面索引清单", rep)
        self.assertIn("atlas_faces.json", rep)
        self.assertIn("atlas_07_diff_vs_ref.png", rep)
        self.assertIn("## 8. 图索引", rep)
        self.assertIn("| va |", rep)
        self.assertIn("| vb |", rep)
        self.assertIn("（未提供 `--uv-dir`，跳过 UV 面板）", rep)
        self.assertIn("si", sm["vb"])
        self.assertIsNone(sm["va"]["uv"])  # 没给 --uv-dir 不能伪造 UV 读数
        with open(os.path.join(out, "atlas_ranking.json"), encoding="utf-8") as fh:
            rk = json.load(fh)
        self.assertEqual(set(rk["values"].keys()), {"va", "vb"})
        self.assertIn("pareto", rk)
        self.assertIn("recommendation", rk)
        self.assertIn(rk["recommendation"]["label"], ("va", "vb"))
        self.assertIn("basis", rk["recommendation"])
        self.assertIn("si_max_mm", rk["winners"])
        self.assertNotIn("uv_islands", [m["key"] for m in rk["metrics"]])  # 无 UV 不进排名
        # 默认 --xcheck off：不得凭空写对拍文件/段落
        self.assertFalse(os.path.exists(os.path.join(out, "atlas_crosscheck.json")))
        self.assertNotIn("### 2c", rep)
        with open(os.path.join(out, "atlas_faces.json"), encoding="utf-8") as fh:
            af = json.load(fh)
        self.assertEqual(af["line_mm"], 0.5)
        va_rows = af["va"]["deep_ge_line"]
        self.assertGreaterEqual(len(va_rows), 1)
        self.assertEqual(va_rows, sorted(va_rows, key=lambda x: (-x[1], x[0])))  # 深度降序
        self.assertEqual(af["vb"]["deep_ge_line"], [])
        self.assertIn("visible_deep", af["va"])
        self.assertIn("seen_ratio", af["va"]["clusters"][0]) if af["va"]["clusters"] else None

    def test_cli_xcheck_pml_if_available(self):
        try:
            import pymeshlab  # noqa: F401
        except ImportError:
            self.skipTest("pymeshlab 未安装；--xcheck pml 为可选功能")
        a = _write(CROSS, "va.obj")
        b = _write(CUBE, "vb.obj")
        out = tempfile.mkdtemp()
        rc = SA.main([a, b, "--out", out, "--labels", "va,vb", "--cluster-line-mm", "0.5",
                      "--xcheck", "pml"])
        self.assertEqual(rc, 0)
        import json
        with open(os.path.join(out, "atlas_crosscheck.json"), encoding="utf-8") as fh:
            xc = json.load(fh)
        self.assertEqual(xc["tool"], "pymeshlab.compute_selection_by_self_intersections_per_face")
        self.assertEqual(xc["line_mm"], 0.5)
        self.assertIsNotNone(xc["va"])
        self.assertGreaterEqual(xc["va"]["inter_ge_line"], 1)
        self.assertAlmostEqual(xc["va"]["recall_ge_line"], 1.0, places=2)  # 交叉夹具应被 PML 全部确认
        self.assertIn("ext_zero_faces", xc["va"])
        with open(os.path.join(out, "atlas_report.md"), encoding="utf-8") as fh:
            rep = fh.read()
        self.assertIn("### 2c 外部对拍", rep)
        self.assertIn("atlas_crosscheck.json", rep)

    def test_cli_missing_model_rc2(self):
        out = tempfile.mkdtemp()
        rc = SA.main(["/nonexistent/a.obj", "/nonexistent/b.obj", "--out", out])
        self.assertEqual(rc, 2)
        rc = SA.main([_write(CROSS), "--out", out])  # 单版也不该出图
        self.assertEqual(rc, 2)
        a = _write(CROSS, "va.obj")
        b = _write(CUBE, "vb.obj")
        rc = SA.main([a, b, "--out", out, "--labels", "va,vb", "--ref", "nope"])  # 基准不在 labels
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
