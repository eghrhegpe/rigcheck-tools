# -*- coding: utf-8 -*-
"""tests for uv/uv_incremental_weld.py — 合法初值增量缝合的纯逻辑回归。"""
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from uv import uv_incremental_weld as W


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
        # 缝长在合并后索引口径下为 0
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

    def test_region_rings_grow_with_distance(self):
        V, VT, F, FT = two_quads(gap=0.5)
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        seeds = sorted({t for p in pairs for t in p})
        r0 = W.region_geodesic_rings(F, FT, seeds, 0)
        r1 = W.region_geodesic_rings(F, FT, seeds, 1)
        self.assertEqual(len(r0), len(set(seeds)))
        self.assertGreaterEqual(len(r1), len(r0))


if __name__ == "__main__":
    unittest.main()
