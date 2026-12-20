# -*- coding: utf-8 -*-
"""tests for tools/uv/uv_incremental_weld.py — 合法初值增量缝合的纯逻辑回归。"""
import os
import sys
import unittest
from unittest.mock import patch

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.uv import uv_incremental_weld as W


def two_quads(gap=0.5, overlap=False):
    V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]], float)
    F = [[0, 1, 2, 3], [1, 4, 5, 2]]
    FT = [[0, 1, 2, 3], [4, 5, 6, 7]]
    if overlap:
        # 右侧岛向左压进左岛区域，制造跨岛重叠但各自面仍正定向
        VT = np.array([[0, 0], [1, 0], [1, 1], [0, 1],
                       [0.2, 0], [1.2, 0], [1.2, 1], [0.2, 1]], float)
    else:
        VT = np.array([[0, 0], [1, 0], [1, 1], [0, 1],
                       [1 + gap, 0], [2 + gap, 0], [2 + gap, 1], [1 + gap, 1]], float)
    return V, VT, F, FT


class TestResolveAndTopology(unittest.TestCase):
    def test_resolve_pairs_from_cut_edge(self):
        V, VT, F, FT = two_quads()
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        self.assertEqual([(a, b) for _, a, b in pairs], [(1, 4), (2, 7)])
        topo = W.simulate_weld_topology(F, FT, pairs)
        self.assertTrue(topo["ok"], topo)
        self.assertEqual(topo["nonmanifold_edge_count"], 0)
        self.assertEqual(topo["boundary_loops"], 1)  # 焊接后两矩形共边成一个外边界环

    def test_topology_rejects_degenerate_after_merge(self):
        V, VT, F, FT = two_quads()
        # 把同一三角形面的两个角点焊在一起 → 合并后该面退化
        F2 = [[0, 1, 2]]
        FT2 = [[0, 1, 2]]
        topo = W.simulate_weld_topology(F2, FT2, [(0, 1)])
        self.assertFalse(topo["ok"])
        self.assertEqual(topo["reason"], "degenerate_face")

    def test_topology_rejects_nonmanifold_uv_edge(self):
        F2 = [[0, 1, 2], [1, 2, 3], [1, 2, 4]]
        FT2 = [[0, 1, 2], [3, 4, 5], [6, 7, 8]]
        # 三面共享合并后的边 (vt1, vt2)
        topo = W.simulate_weld_topology(F2, FT2, [(1, 4), (2, 5), (1, 7), (2, 8)])
        self.assertFalse(topo["ok"])
        self.assertEqual(topo["reason"], "nonmanifold_uv_edge")


def _same_value(a, b):
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        return (isinstance(a, np.ndarray) and isinstance(b, np.ndarray)
                and a.shape == b.shape and a.dtype == b.dtype
                and np.array_equal(a, b, equal_nan=True))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_value(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return type(a) is type(b) and len(a) == len(b) and all(
            _same_value(x, y) for x, y in zip(a, b))
    if isinstance(a, float) and isinstance(b, float) and np.isnan(a) and np.isnan(b):
        return True
    return a == b


class TestIncrementalWeld(unittest.TestCase):
    def test_weld_closes_seam_and_stays_legal(self):
        V, VT, F, FT = two_quads(gap=0.5)
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        r = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=1, max_rings=4)
        self.assertEqual(r["status"], "WELDED", r["report"])
        self.assertTrue(r["report"]["final_legal"])
        self.assertEqual(r["report"]["final_audit"]["overlaps"], 0)
        self.assertEqual(r["report"]["final_audit"]["flipped"], 0)
        # 切缝在当前共享 VT 下真正消失：共享端点坐标严格一致
        self.assertAlmostEqual(float(np.linalg.norm(r["VT"][1] - r["VT"][4])), 0.0, places=12)
        self.assertAlmostEqual(float(np.linalg.norm(r["VT"][2] - r["VT"][7])), 0.0, places=12)
        # 3D 切口长度口径：共边 (1,2) 长 1 单位 = 1000mm；与 UV 间距区分
        self.assertAlmostEqual(W.seam_cut_length_mm(V, [(1, 2)]), 1000.0, places=6)
        self.assertAlmostEqual(W.seam_uv_gap(VT, pairs), 1.0, places=12)
        self.assertEqual(r["FT"][1][0], 1)
        self.assertEqual(r["FT"][1][3], 2)
        # 畸变受控（合成样例局部边拉伸 < 15%）
        self.assertLess(r["report"]["distortion_after"]["max"], 1.15)

    def test_zero_cut_control_returns_legal_unchanged(self):
        V, VT, F, FT = two_quads(gap=0.5)
        r = W.incremental_seam_weld(V, VT, F, FT, [], rings=2)
        self.assertEqual(r["status"], "LEGAL_UNCHANGED")
        self.assertTrue(r["report"]["original_legal"])
        np.testing.assert_allclose(r["VT"], VT)
        self.assertEqual(r["FT"], FT)

    def test_original_invalid_is_rejected_not_repaired(self):
        V, VT, F, FT = two_quads(overlap=True)
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        r = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=1)
        self.assertEqual(r["status"], "REJECT_ORIGINAL_INVALID")
        self.assertFalse(r["report"]["original_legal"])
        np.testing.assert_allclose(r["VT"], VT)

    def test_global_overlap_with_other_island_rolls_back(self):
        V, VT, F, FT = two_quads(gap=0.5)
        # 间隙里放一个独立静态岛（另一个 UV 连通片）
        V2 = np.vstack([V, [[1.25, 0, 0], [1.35, 0, 0], [1.35, 1, 0], [1.25, 1, 0]]])
        F2 = F + [[6, 7, 8, 9]]
        FT2 = FT + [[8, 9, 10, 11]]
        VT2 = np.vstack([VT, [[1.2, 0], [1.35, 0], [1.35, 1], [1.2, 1]]])
        pairs = W.resolve_corner_pairs(F2, FT2, [(1, 2)])
        r = W.incremental_seam_weld(V2, VT2, F2, FT2, pairs, rings=1, max_rings=8)
        # 要么被中间检查拒绝、要么最终全局复核拒绝；无论哪种都不得输出重叠 UV
        self.assertEqual(r["status"], "REJECT_OVERLAP", r["report"])
        self.assertTrue(r["report"]["original_legal"])
        self.assertFalse(r["report"]["final_legal"])
        np.testing.assert_allclose(r["VT"], VT2)
        self.assertEqual(r["FT"], FT2)


    def test_rigid_prealign_closes_island_gap_without_distortion(self):
        # 两个 4x3 网格沿 x=half 共边切开，UV 被布局拉开 2 格；单靠局部拉会拉坏面，
        # 刚体平移预对齐应把间隙收掉且保持形状（畸变 ≈ 1）。
        nx, ny, half, gap = 8, 3, 4, 2.0
        V = np.array([[i, j, 0.0] for j in range(ny + 1) for i in range(nx + 1)], float)
        vid = lambda i, j: j * (nx + 1) + i
        VT = []; lvt = {}; rvt = {}
        for i in range(half + 1):
            for j in range(ny + 1):
                lvt[(i, j)] = len(VT); VT.append([i, j])
        for i in range(half, nx + 1):
            for j in range(ny + 1):
                rvt[(i, j)] = len(VT); VT.append([i + half + gap, j])
        VT = np.array(VT, float)
        F = []; FT = []
        def quad(f, t):
            F.extend([[f[0], f[1], f[2]], [f[0], f[2], f[3]]])
            FT.extend([[t[0], t[1], t[2]], [t[0], t[2], t[3]]])
        for i in range(half):
            for j in range(ny):
                quad([vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)],
                     [lvt[(i, j)], lvt[(i + 1, j)], lvt[(i + 1, j + 1)], lvt[(i, j + 1)]])
        for i in range(half, nx):
            for j in range(ny):
                quad([vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)],
                     [rvt[(i, j)], rvt[(i + 1, j)], rvt[(i + 1, j + 1)], rvt[(i, j + 1)]])
        cut = [(vid(half, j), vid(half, j + 1)) for j in range(ny)]
        pairs = W.resolve_corner_pairs(F, FT, cut)
        r = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=1, max_rings=4)
        self.assertEqual(r["status"], "WELDED", r["report"])
        self.assertGreater(r["report"]["rigid_prealign"]["accepted_alpha"], 0.0)
        self.assertTrue(r["report"]["rigid_prealign"].get("preclosed"))
        self.assertLess(r["report"]["final_distortion"]["max"], 1.01)
        self.assertEqual(r["report"]["final_audit"]["overlaps"], 0)


    def test_rigid_prealign_handles_rotated_island(self):
        # 右侧 UV 岛在重新布局时被旋转 30° 并平移拉开；仅平移无法闭合，Procrustes 刚体对齐应识别并回正。
        import math
        V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]], float)
        F = [[0, 1, 2, 3], [1, 4, 5, 2]]
        FT = [[0, 1, 2, 3], [4, 5, 6, 7]]
        th = math.radians(30.0)
        R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
        base = np.array([[1, 0], [2, 0], [2, 1], [1, 1]], float)
        ctr = base.mean(axis=0)
        right = (base - ctr) @ R.T + ctr + np.array([1.5, 0.2])
        VT = np.vstack([np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float), right])
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        r = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=1, max_rings=4)
        self.assertEqual(r["status"], "WELDED", r["report"])
        rp = r["report"]["rigid_prealign"]
        self.assertGreater(rp["accepted_alpha"], 0.0)
        self.assertAlmostEqual(abs(rp["rotation_deg"]), 30.0, places=4)
        self.assertLess(r["report"]["final_distortion"]["max"], 1.001)
        self.assertEqual(r["report"]["final_audit"]["overlaps"], 0)

    @staticmethod
    def _rotated_pair_mesh(offset_uv=(0.0, 0.0)):
        import math
        V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [2, 0, 0], [2, 1, 0]], float)
        F = [[0, 1, 2, 3], [1, 4, 5, 2]]
        FT = [[0, 1, 2, 3], [4, 5, 6, 7]]
        th = math.radians(30.0)
        R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
        base = np.array([[1, 0], [2, 0], [2, 1], [1, 1]], float)
        ctr = base.mean(axis=0)
        right = (base - ctr) @ R.T + ctr + np.array([1.5, 0.2])
        VT = np.vstack([np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float), right])
        return V, VT + np.asarray(offset_uv, float), F, FT

    def test_rigid_prealign_is_invariant_to_uv_index_permutation(self):
        V, VT, F, FT = self._rotated_pair_mesh()
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        expected, expected_info = W.rigid_prealign_uv(V, VT, F, FT, pairs, all_faces=[0, 1])
        self.assertAlmostEqual(expected_info["rotation_deg"], -30.0, places=6)
        self.assertEqual(expected_info["gap_after"], 0.0)
        # First order interleaves the seam endpoints; second also swaps component IDs.
        for order in ([0, 1, 7, 3, 4, 5, 6, 2], [7, 4, 0, 1, 2, 6, 3, 5]):
            with self.subTest(order=order):
                old_to_new = np.argsort(order)
                ft = [[int(old_to_new[t]) for t in face] for face in FT]
                renumbered = VT[order]
                pairs = W.resolve_corner_pairs(F, ft, [(1, 2)])
                aligned, info = W.rigid_prealign_uv(V, renumbered, F, ft, pairs, all_faces=[0, 1])
                self.assertEqual(info["accepted_alpha"], 1.0)
                self.assertEqual(info["gap_after"], 0.0, info)
                self.assertAlmostEqual(info["rotation_deg"], expected_info["rotation_deg"], places=6)
                np.testing.assert_allclose(aligned[old_to_new], expected, atol=1e-10, rtol=0)
                result = W.incremental_seam_weld(V, renumbered, F, ft, pairs, rings=1, max_rings=1)
                self.assertEqual(result["report"]["reason"], "rigid_prealign_snap_closed_and_legal")
                self.assertEqual(result["status"], "WELDED")
                self.assertEqual(result["report"]["final_audit"]["overlaps"], 0)

    def test_multi_seam_groups_prealign_each_rotated_pair_independently(self):
        V1, VT1, F1, FT1 = self._rotated_pair_mesh((0.0, 0.0))
        V2, VT2, F2, FT2 = self._rotated_pair_mesh((0.0, 5.0))
        V = np.vstack([V1, V2 + np.array([10.0, 0.0, 0.0])])
        VT = np.vstack([VT1, VT2])
        F = F1 + [[v + 6 for v in f] for f in F2]
        FT = FT1 + [[t + 8 for t in f] for f in FT2]
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2), (7, 8)])
        uv, info = W.rigid_prealign_uv(V, VT, F, FT, pairs, all_faces=list(range(len(F))))
        self.assertEqual(info["seam_groups"], 2)
        self.assertEqual(info["accepted_alpha"], 1.0)
        self.assertEqual(len(info["groups"]), 2)
        for g in info["groups"]:
            self.assertEqual(g["accepted_alpha"], 1.0)
            self.assertAlmostEqual(abs(g["rotation_deg"]), 30.0, places=4)
        self.assertLess(info["gap_after"], 1e-6)
        r = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=1, max_rings=4)
        self.assertEqual(r["status"], "WELDED", r["report"])
        self.assertEqual(r["report"]["reason"], "rigid_prealign_snap_closed_and_legal")
        self.assertEqual(r["report"]["rigid_prealign"]["seam_groups"], 2)
        self.assertLess(r["report"]["final_distortion"]["max"], 1.001)

    def test_rigid_prealign_tries_alternative_placement_split_around_obstacle(self):
        # 左右两方块共享切口；中间放一个第三方静态岛。
        # 把右岛移到左岛会压到障碍，必须改试「把左岛移到右岛」(split=1)。
        V, VT, F, FT = two_quads(gap=3.0)
        V2 = np.vstack([V, [[1.2, 0, 0], [1.8, 0, 0], [1.8, 1, 0], [1.2, 1, 0]]])
        F2 = F + [[6, 7, 8, 9]]
        FT2 = FT + [[8, 9, 10, 11]]
        VT2 = np.vstack([VT, [[1.2, 0], [1.8, 0], [1.8, 1], [1.2, 1]]])
        pairs = W.resolve_corner_pairs(F2, FT2, [(1, 2)])
        uv, info = W.rigid_prealign_uv(V2, VT2, F2, FT2, pairs, all_faces=list(range(len(F2))))
        self.assertEqual(info["accepted_alpha"], 1.0)
        self.assertEqual(info["placement_split"], 1.0)
        self.assertLess(info["gap_after"], 1e-8)
        r = W.incremental_seam_weld(V2, VT2, F2, FT2, pairs, rings=1, max_rings=4)
        self.assertEqual(r["status"], "WELDED", r["report"])
        self.assertEqual(r["report"]["reason"], "rigid_prealign_snap_closed_and_legal")
        self.assertLess(r["report"]["final_distortion"]["max"], 1.001)

    def test_snap_merge_modes_preserve_selected_side_coords(self):
        uv = np.array([[0, 0], [0, 1], [2, 0], [2, 1]], float)
        FT = [[0, 2, 1, 3]]
        pairs = [(0, 2), (1, 3)]
        mean_uv, mean_ft = W._snap_merge_seam_mode(uv, FT, pairs, "mean")
        np.testing.assert_allclose(mean_uv[0], [1, 0])
        np.testing.assert_allclose(mean_uv[1], [1, 1])
        self.assertEqual(mean_ft, [[0, 0, 1, 1]])
        first_uv, first_ft = W._snap_merge_seam_mode(uv, FT, pairs, "first")
        np.testing.assert_allclose(first_uv[0], [0, 0])
        np.testing.assert_allclose(first_uv[1], [0, 1])
        self.assertEqual(first_ft, mean_ft)
        last_uv, last_ft = W._snap_merge_seam_mode(uv, FT, pairs, "last")
        np.testing.assert_allclose(last_uv[0], [2, 0])
        np.testing.assert_allclose(last_uv[1], [2, 1])
        self.assertEqual(last_ft, mean_ft)
        median_uv, _ = W._snap_merge_seam_mode(uv, FT, pairs, "median")
        np.testing.assert_allclose(median_uv[0], [1, 0])

    def test_region_rings_grow_with_distance(self):
        V, VT, F, FT = two_quads(gap=0.5)
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        seeds = sorted({t for p in pairs for t in p})
        r0 = W.region_geodesic_rings(F, FT, seeds, 0)
        r1 = W.region_geodesic_rings(F, FT, seeds, 1)
        self.assertEqual(len(r0), len(set(seeds)))
        self.assertGreaterEqual(len(r1), len(r0))

    def test_search_legal_alpha_refines_beyond_half(self):
        """满步非法但 0.75 仍合法时，应二分找到 0.5 以上的最大合法步长。"""
        V = np.zeros((3, 3), float)
        uv = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]], float)

        def apply_fn(alpha):
            cand = uv.copy()
            cand[2, 1] = 1.0 - (4.0 / 3.0) * alpha  # >0 当且仅当 alpha < 0.75
            return cand

        a, best_uv, audit = W._search_legal_alpha(
            V, uv, [[0, 1, 2]], [[0, 1, 2]], [0], apply_fn=apply_fn, max_alpha_steps=20)
        self.assertGreater(a, 0.74)
        self.assertLessEqual(a, 0.75)
        self.assertIsNotNone(best_uv)
        self.assertEqual(audit.get("flipped", 0), 0)
        ok, _ = W._legal_on_faces(V, apply_fn(0.75), [[0, 1, 2]], [[0, 1, 2]], [0])
        self.assertFalse(ok)
        # 粗步长备选仍取 1/2^k 档位，作为独立合法基态保留
        a_coarse, _, _ = W._search_legal_alpha(
            V, uv, [[0, 1, 2]], [[0, 1, 2]], [0], apply_fn=apply_fn, max_alpha_steps=20,
            refine=False)
        self.assertAlmostEqual(a_coarse, 0.5)


    def test_prealign_helpers_param_modes(self):
        F = [[0, 1, 2, 3], [4, 5, 6, 7]]
        FT = [[0, 1, 2, 3], [4, 5, 6, 7]]
        qa = np.array([[0., 0.], [1., 0.], [1., 1.], [0., 1.]])
        th = np.pi / 4
        rm = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
        qb = qa @ rm.T + np.array([2., 0.])
        VT = np.vstack([qa, qb])
        V = np.zeros((8, 3), float)
        pairs = [(2, 6), (3, 7)]
        kw = dict(all_faces=[0, 1], max_alpha_steps=5, alpha_refine=True)
        a = W.rigid_prealign_uv(V, VT, F, FT, pairs, **kw)
        b = W.rigid_prealign_uv(V, VT, F, FT, pairs, params=kw)
        self.assertTrue(_same_value(a, b))
        self.assertIs(W.normalize_rigid_prealign_params()["all_faces"], W._REQUIRED)
        self.assertEqual(W.normalize_rigid_prealign_params()["max_alpha_steps"], 20)
        with self.assertRaisesRegex(TypeError, "missing 1 required positional argument: 'all_faces'"):
            W.rigid_prealign_uv(V, VT, F, FT, pairs)
        with self.assertRaisesRegex(TypeError, "unknown rigid_prealign_uv params"):
            W.rigid_prealign_uv(V, VT, F, FT, pairs, all_faces=[0, 1], bogus=1)
        with self.assertRaisesRegex(ValueError, "unknown rigid_prealign_uv params"):
            W.rigid_prealign_uv(V, VT, F, FT, pairs, params={"bogus": 1})
        for bad_call in (lambda: W.rigid_prealign_uv(V, VT, F, FT, pairs, [0, 1]),
                         lambda: W.rigid_prealign_uv(V, VT, F, FT, pairs, *kw.values()),
                         lambda: W.rigid_prealign_uv(V, VT, F, FT, pairs, [0], 5, True, 1)):
            with self.assertRaises(TypeError):
                bad_call()

        geom = (V, VT, F, FT)
        cross = [(2, 6), (3, 7)]
        audit_cfg = ([0, 1], 5)
        ginfo = {"components": [0, 1], "accepted_alpha": 0.0}
        kwf = dict(audit_cfg=audit_cfg, group_info=ginfo,
                   full_step_only=True, alpha_refine=False)
        fa = W._fit_component_pair(geom, [0, 1, 2, 3], [4, 5, 6, 7], cross, pairs, **kwf)
        fb = W._fit_component_pair(geom, [0, 1, 2, 3], [4, 5, 6, 7], cross, pairs, params=kwf)
        self.assertTrue(_same_value(fa, fb))
        with self.assertRaisesRegex(TypeError, "missing 1 required positional argument: 'group_info'"):
            W._fit_component_pair(geom, [0, 1, 2, 3], [4, 5, 6, 7], cross, pairs,
                                  audit_cfg=audit_cfg)
        with self.assertRaisesRegex(TypeError, "unknown _fit_component_pair params"):
            W._fit_component_pair(geom, [0, 1, 2, 3], [4, 5, 6, 7], cross, pairs,
                                  audit_cfg=audit_cfg, group_info=ginfo, bogus=1)
        for bad_call in (lambda: W._fit_component_pair(geom, [0, 1, 2, 3], [4, 5, 6, 7], cross, pairs,
                                                       *kwf.values()),
                         lambda: W._fit_component_pair(geom, [0, 1, 2, 3], [4, 5, 6, 7], cross, pairs,
                                                       audit_cfg, ginfo)):
            with self.assertRaises(TypeError):
                bad_call()

        pairs2 = W._pairs_vt(pairs)
        comp, groups = W._vt_components(F, FT, len(VT))
        ctx = W._ComponentMeshContext(V, F, FT, comp, groups, pairs2)
        kwa = dict(all_faces=[0, 1], max_alpha_steps=5, alpha_refine=True)
        aa = W._align_component_group(ctx, VT, [0, 1], **kwa)
        ab = W._align_component_group(ctx, VT, [0, 1], params=kwa)
        self.assertTrue(_same_value(aa, ab))
        with self.assertRaisesRegex(TypeError, "missing 2 required positional arguments"):
            W._align_component_group(ctx, VT, [0, 1])
        with self.assertRaisesRegex(TypeError, "unknown _align_component_group params"):
            W._align_component_group(ctx, VT, [0, 1], all_faces=[0, 1], max_alpha_steps=5, bogus=1)
        for bad_call in (lambda: W._align_component_group(ctx, VT, [0, 1], *kwa.values()),
                         lambda: W._align_component_group(ctx, VT, [0, 1], [0, 1], 5,
                                                          alpha_refine=True)):
            with self.assertRaises(TypeError):
                bad_call()

        vt = np.array([[0., 0.], [1., 0.], [0., 1.]])

        def apply_fn(alpha):
            cand = vt.copy()
            cand[2, 1] = 1.0 - (4.0 / 3.0) * alpha
            return cand

        kws = dict(apply_fn=apply_fn, max_alpha_steps=20, refine=False)
        sa = W._search_legal_alpha(np.zeros((3, 3)), vt, [[0, 1, 2]], [[0, 1, 2]], [0], **kws)
        sb = W._search_legal_alpha(np.zeros((3, 3)), vt, [[0, 1, 2]], [[0, 1, 2]], [0], params=kws)
        self.assertTrue(_same_value(sa, sb))
        with self.assertRaisesRegex(TypeError, "missing 2 required positional arguments"):
            W._search_legal_alpha(np.zeros((3, 3)), vt, [[0, 1, 2]], [[0, 1, 2]], [0])
        with self.assertRaisesRegex(TypeError, "missing 1 required positional argument: 'max_alpha_steps'"):
            W._search_legal_alpha(np.zeros((3, 3)), vt, [[0, 1, 2]], [[0, 1, 2]], [0], apply_fn=apply_fn)
        with self.assertRaisesRegex(ValueError, "unknown _search_legal_alpha params"):
            W._search_legal_alpha(np.zeros((3, 3)), vt, [[0, 1, 2]], [[0, 1, 2]], [0], params={"bogus": 1})
        for bad_call in (lambda: W._search_legal_alpha(np.zeros((3, 3)), vt, [[0, 1, 2]],
                                                       [[0, 1, 2]], [0], *kws.values()),
                         lambda: W._search_legal_alpha(np.zeros((3, 3)), vt, [[0, 1, 2]],
                                                       [[0, 1, 2]], [0], apply_fn, 20)):
            with self.assertRaises(TypeError):
                bad_call()


class TestPerGroupRepair(unittest.TestCase):
    def test_per_group_targets_fix_opposite_side_flips(self):
        """全局 first/last 各会压翻一侧；逐组选目标应同时消掉两处翻转。"""
        cur = np.array([
            [0.0, 0.0], [0.0, 1.0], [2.0, 0.5], [0.5, 0.5],
            [0.0, 0.0], [0.0, 1.0], [2.0, 0.5], [0.5, 0.5],
        ], float)
        pairs = [(0, 1), (4, 5)]
        tris = [(0, 2, 3), (5, 6, 7)]
        uv, info = W._repair_merged_seam_targets(cur, cur, pairs, tris)
        self.assertEqual(info["bad_triangles"], 0)
        # 两组目标必须落在中位线的相反两侧，既消翻转又允许取更靠近均值的内部点
        self.assertLess(float(uv[0, 1]), 0.5)
        self.assertAlmostEqual(float(uv[0, 1]), float(uv[1, 1]))
        self.assertGreater(float(uv[4, 1]), 0.5)
        self.assertAlmostEqual(float(uv[4, 1]), float(uv[5, 1]))

    def test_repair_targets_follow_quality_ranking_among_legal_candidates(self):
        """所有候选都无翻转时，quality_fn 应能选中畸变更低的连续内部落位。"""
        cur = np.array([
            [0.0, 0.0], [0.0, 1.0], [2.0, 0.5], [0.5, 0.5],
            [0.0, 0.0], [0.0, 1.0], [2.0, 0.5], [0.5, 0.5],
        ], float)
        pairs = [(0, 1), (4, 5)]
        tris = [(0, 2, 3), (5, 6, 7)]
        quality = lambda uv: abs(float(uv[0, 1]) - 0.25) + abs(float(uv[4, 1]) - 0.75)
        uv, info = W._repair_merged_seam_targets(
            cur, cur, pairs, tris, quality_fn=quality)
        self.assertEqual(info["bad_triangles"], 0)
        self.assertAlmostEqual(float(uv[0, 1]), 0.25)
        self.assertAlmostEqual(float(uv[4, 1]), 0.75)


class TestDecoupledExactClosure(unittest.TestCase):
    def test_try_repair_exact_merge_when_all_global_modes_fail(self):
        """全局 mean/first/last 都非法时，逐组精确闭合仍应找到合法目标。"""
        cur = np.array([
            [0.0, 0.0], [0.0, 1.0], [2.0, 0.5], [0.5, 0.5],
            [0.0, 0.0], [0.0, 1.0], [0.5, 0.5], [2.0, 0.5],
        ], float)
        pairs = [(0, 1), (4, 5)]
        tris = [(0, 2, 3), (5, 6, 7)]
        F = [[0, 2, 3], [5, 6, 7]]
        FT = [[0, 2, 3], [5, 6, 7]]
        V = np.zeros((8, 3))
        V[:, :2] = cur
        self.assertTrue(W._legal_on_faces(V, cur, F, FT, [0, 1])[0])
        for mode in ("mean", "median", "first", "last"):
            uv, ft = W._snap_merge_seam_mode(cur, FT, pairs, mode)
            self.assertFalse(W._legal_on_faces(V, uv, F, ft, [0, 1])[0])
        rest = W._distortion(cur, cur, tris)
        ctx = W._ClosureContext(V, F, FT, cur, tris, [0, 1], pairs)
        res, opts = W._try_repair_exact_merge(ctx, cur, cur, rest, 0.02)
        self.assertIsNotNone(res, opts)
        self.assertTrue(res["mode"].startswith("per_group_repair"))
        self.assertTrue(W._legal_on_faces(V, res["uv"], F, res["ft"], [0, 1])[0])
        self.assertTrue(W._distortion_within_limit(res["dist"], rest, 0.02))


class TestClosedTopologyRelaxation(unittest.TestCase):
    def _two_open_triangles(self):
        # 两块 UV 岛沿 3D 边 (0,1) 切开；原布局在接缝处错开 0.4，
        # 直接取平均精确合并会使边长畸变约 1.163，超过既有 1.15 预算。
        V = np.array([[0, 0, 0], [0, 1, 0], [-1, .5, 0], [1.4, .5, 0]], float)
        F = [[0, 1, 2], [1, 0, 3]]
        FT = [[0, 1, 2], [4, 3, 5]]
        VT = np.array([[0, 0], [0, 1], [-1, .5], [.4, 0], [.4, 1], [1.4, .5]], float)
        pairs = W._pairs_vt(W.resolve_corner_pairs(F, FT, [(0, 1)]))
        return V, VT, F, FT, pairs

    def test_shared_topology_preserves_ordered_roots_and_unused_coordinates(self):
        initial = np.array([[0, 0], [1, 0], [0, 1], [9, 9]], float)
        rest = W._triangles([[0, 1, 2]], [[0, 1, 2]])
        topology = W._closed_seam_topology(len(initial), [[0, 1, 2]], [(2, 1), (1, 0)], rest)
        self.assertEqual(topology.root_of, (2, 2, 2, 3))
        self.assertEqual(topology.merged_ft, [[2, 2, 2]])
        self.assertEqual(topology.rest_triangles, ((0, 1, 2),))
        uv = W._solve_closed_uv(initial, initial, topology)
        np.testing.assert_array_equal(uv, initial)
        self.assertFalse(np.shares_memory(uv, initial))

    def test_closed_arap_recovers_legal_over_budget_merge(self):
        V, VT, F, FT, pairs = self._two_open_triangles()
        tris = W._triangles(F, FT)
        ref = W._distortion(VT, VT, tris)
        ctx = W._ClosureContext(V, F, FT, VT, tris, [0, 1], pairs)
        base, ft_merged = W._snap_merge_seam_mode(VT, FT, pairs, "mean")
        ok, info = W._legal_on_faces(V, base, F, ft_merged, [0, 1])
        self.assertTrue(ok, info)
        dist0 = W._distortion(base, VT, tris)
        self.assertFalse(W._distortion_within_limit(dist0, ref, 0.02))
        previous = base.copy()
        with patch.object(W, "_union_find", wraps=W._union_find) as dsu:
            res = W._try_relax_closed_candidate(ctx, base, ref, 0.02)
        self.assertEqual(dsu.call_count, 1)
        np.testing.assert_array_equal(base, previous)
        self.assertIsNotNone(res)
        self.assertTrue(W._legal_on_faces(V, res["uv"], F, res["ft"], [0, 1])[0])
        self.assertTrue(W._distortion_within_limit(res["dist"], ref, 0.02))
        self.assertLess(res["dist"]["p99"], 1.15)
        self.assertEqual(res["ft"], [[0, 1, 2], [1, 0, 5]])
        self.assertEqual(res["relax_alpha"], 1.0)
        np.testing.assert_allclose(
            res["uv"], [[.2, 0], [.2, 1], [-.8, .5], [.2, 0], [.2, 1], [1.2, .5]],
            atol=1e-9, rtol=0)
        # 接缝在变量层面共享同一坐标，而不是仅靠弹簧拉近
        for a, b in pairs:
            self.assertAlmostEqual(float(np.linalg.norm(res["uv"][a] - res["uv"][b])), 0.0)

    def test_closed_relaxation_requires_legal_base(self):
        V, VT, F, FT, pairs = self._two_open_triangles()
        tris = W._triangles(F, FT)
        ref = W._distortion(VT, VT, tris)
        ctx = W._ClosureContext(V, F, FT, VT, tris, [0, 1], pairs)
        base, ft_merged = W._snap_merge_seam_mode(VT, FT, pairs, "mean")
        base[5] = [-0.5, 0.5]
        self.assertFalse(W._legal_on_faces(V, base, F, ft_merged, [0, 1])[0])
        with patch.object(W, "_solve_closed_uv", side_effect=AssertionError("illegal base must not solve")):
            self.assertIsNone(W._try_relax_closed_candidate(ctx, base, ref, 0.02))

    def test_closed_arap_can_stay_over_budget_after_all_legal_trials(self):
        V, VT, F, FT, pairs = self._two_open_triangles()
        VT[3:, 1] *= 2
        tris = W._triangles(F, FT)
        ref = W._distortion(VT, VT, tris)
        ctx = W._ClosureContext(V, F, FT, VT, tris, [0, 1], pairs)
        base, merged = W._snap_merge_seam_mode(VT, FT, pairs, "mean")
        previous = base.copy()
        with (patch.object(W, "_union_find", wraps=W._union_find) as dsu,
              patch.object(W, "_legal_on_faces", wraps=W._legal_on_faces) as audit):
            res = W._try_relax_closed_candidate(ctx, base, ref, 0.02)
        self.assertIsNone(res)
        self.assertEqual(dsu.call_count, 1)
        self.assertEqual(audit.call_count, 5)
        for call in audit.call_args_list:
            v, uv, f, ft, faces = call.args
            self.assertEqual(ft, merged)
            self.assertTrue(W._legal_on_faces(v, uv, f, ft, faces)[0])
        np.testing.assert_array_equal(base, previous)

    def test_exact_closure_modes_prefers_direct_snap_then_relaxation(self):
        V, VT, F, FT, pairs = self._two_open_triangles()
        tris = W._triangles(F, FT)
        ref = W._distortion(VT, VT, tris)
        ctx = W._ClosureContext(V, F, FT, VT, tris, [0, 1], pairs)

        # 小间隙：mean 直接合法且在预算内，不应进入松弛，也不尝试后续模式
        near = VT.copy()
        near[3:5, 0] = 0.05
        near[5, 0] = 1.05
        res, opts, tried, _first = W._try_exact_closure_modes(ctx, near, ref, 0.02)
        self.assertIsNotNone(res)
        self.assertEqual(res["mode"], "mean")
        self.assertFalse(res.get("relaxed"))
        self.assertEqual(tried, ["mean"])
        self.assertEqual(len(opts), 1)

        # 大间隙：直接 snap 超预算，统一 helper 在合法候选上尝试闭缝松弛
        res2, opts2, tried2, _first2 = W._try_exact_closure_modes(ctx, VT, ref, 0.02)
        self.assertIsNotNone(res2)
        self.assertTrue(res2.get("relaxed"))
        self.assertEqual(tried2, ["mean", "median", "first", "last"])
        self.assertTrue(opts2[-1].get("relaxed"))

    def test_repair_exact_merge_uses_closed_relaxation_when_legal_over_budget(self):
        V, VT, F, FT, pairs = self._two_open_triangles()
        tris = W._triangles(F, FT)
        ref = W._distortion(VT, VT, tris)
        ctx = W._ClosureContext(V, F, FT, VT, tris, [0, 1], pairs)
        res, opts = W._try_repair_exact_merge(ctx, VT, VT, ref, 0.02)
        self.assertIsNotNone(res, opts)
        self.assertTrue(res.get("relaxed"), res)
        self.assertTrue(W._legal_on_faces(V, res["uv"], F, res["ft"], [0, 1])[0])
        self.assertTrue(W._distortion_within_limit(res["dist"], ref, 0.02))

    def test_solve_local_uv_param_modes(self):
        F = np.array([[0, 1, 2], [1, 3, 2]], dtype=object)
        FT = np.array([[0, 1, 2], [1, 3, 2]], dtype=object)
        VT = np.array([[0., 0.], [1., 0.], [0., 1.], [1., 1.]], float)
        rest = np.array([[0., 0.], [1.2, .1], [-.1, 1.1], [1., 1.3]], float)
        kw = dict(seam_pairs=[(0, 2)], seam_strength=2., preserve=.5,
                  arap_weight=2., iterations=2, seam_target=None)
        a = W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], **kw)
        b = W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], params=kw)
        np.testing.assert_array_equal(a, b)
        norm = W.normalize_solve_local_uv_params()
        self.assertIs(norm["seam_pairs"], W._REQUIRED)
        self.assertIs(norm["seam_strength"], W._REQUIRED)
        self.assertEqual(norm["preserve"], 1.)
        self.assertEqual(norm["arap_weight"], 1.)
        self.assertEqual(norm["iterations"], 8)
        self.assertIsNone(norm["seam_target"])
        with self.assertRaisesRegex(TypeError, "missing required argument: 'seam_pairs'"):
            W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3])
        with self.assertRaisesRegex(TypeError, "missing required argument: 'seam_strength'"):
            W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], seam_pairs=[(0, 2)])
        with self.assertRaises(TypeError):
            W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], 1, 2, 3, 4, 5, 6, 7)
        with self.assertRaises(TypeError):
            W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], [(0, 2)], 2., seam_strength=3.)
        with self.assertRaisesRegex(TypeError, "unknown solve_local_uv params"):
            W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], seam_pairs=[(0, 2)],
                             seam_strength=1., bogus=2)
        with self.assertRaises(TypeError):
            W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], *kw.values())
        with self.assertRaisesRegex(ValueError, "unknown solve_local_uv params"):
            W.solve_local_uv(VT, rest, F, FT, [0, 1, 2, 3], params={"bogus": 1})


if __name__ == "__main__":
    unittest.main()
