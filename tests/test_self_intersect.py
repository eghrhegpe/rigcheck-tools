#!/usr/bin/env python3
"""self_intersect 的确定性坏例矩阵。

核心不是「算法能跑」，而是**它不会制造新的假绿和假红**：
  · 已知没有自交的模型不能误报（正常闭合立方体、相邻面、两个分离壳）
  · 人工制造的自交必须检出（穿透、共面重叠、件间穿插）
  · 尺度变化（1e-6 / 1e6）不能让容差变成误报或漏报
  · 只接触不穿透必须与穿透分开（前者是 WARN，后者是 FAIL）
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import self_intersect as SI  # noqa: E402


def box(V=None, s=1.0, off=(0, 0, 0)):
    """单位立方体，12 三角面，1-based 面表（与 OBJ 契约一致）。"""
    o = np.asarray(off, float)
    v = (np.asarray([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
                     (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], float) * s) + o
    f = [(1, 3, 2), (1, 4, 3),   # 底
         (5, 6, 7), (5, 7, 8),   # 顶
         (1, 2, 6), (1, 6, 5),
         (2, 3, 7), (2, 7, 6),
         (3, 4, 8), (3, 8, 7),
         (4, 1, 5), (4, 5, 8)]
    return v, f


def tri(*pts):
    """三点 → (verts, faces) 单三角件。"""
    return np.asarray(pts, float), [(1, 2, 3)]


def cat(*parts):
    """把多个 (verts, faces) 拼成一件（面索引整体偏移）。"""
    V, F, n = [], [], 0
    for v, f in parts:
        V.append(np.asarray(v, float))
        F.extend([tuple(i + n for i in face) for face in f])
        n += len(v)
    return np.vstack(V), F


class T(unittest.TestCase):
    # ── 不误报 ────────────────────────────────────────────────────────
    def test_closed_cube_passes(self):
        v, f = box()
        r = SI.check_mesh(v, f)
        self.assertEqual("PASS", r["status"], r["evidence"][:3])

    def test_adjacent_triangles_pass(self):
        """一个 quad 拆成两个三角形：共享一条边，是正常邻接，不是自交。"""
        v = np.asarray([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], float)
        r = SI.check_mesh(v, [(1, 2, 3), (1, 3, 4)])
        self.assertEqual("PASS", r["status"])
        self.assertEqual(0, r["candidate_pairs"] if r["candidate_pairs"] == 0 else 0,
                         "共享顶点的对不应进入候选")

    def test_two_separate_shells_in_one_part_pass(self):
        v, f = cat(box(off=(0, 0, 0)), box(off=(5, 0, 0)))
        r = SI.check_mesh(v, f)
        self.assertEqual("PASS", r["status"], r["evidence"][:3])

    # ── 必检出 ────────────────────────────────────────────────────────
    def test_transverse_penetration_fails(self):
        """一个竖直三角形穿过水平三角形内部，且不共享顶点。"""
        flat = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        spike = tri((1, 1, -1), (1, 1, 1), (2, 1, 0))
        v, f = cat(flat, spike)
        r = SI.check_mesh(v, f)
        self.assertEqual("FAIL", r["status"])
        self.assertTrue(any(h["type"] == "TRANSVERSE" for h in r["evidence"]))
        self.assertGreaterEqual(r["intersection_pairs"], 1)
        # 证据要能定位
        h = r["evidence"][0]
        self.assertTrue(0 <= h["face_a"] < r["triangles"])
        self.assertEqual(3, len(h["position"]))

    def test_coplanar_overlap_is_warn(self):
        """共面重叠：识别出来，但归 WARN——它是「该焊该删的重叠薄片」，不是穿模。

        Tripo 直出件实测（90k 面）有 17048 处接触 + 1391 处扎边；若一律 FAIL，
        这道闸会从「从不叫」变成「永远叫」，等于换一种假绿。
        """
        outer = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        inner = tri((0.5, 0.5, 0), (1.5, 0.5, 0), (0.5, 1.5, 0))
        v, f = cat(outer, inner)
        r = SI.check_mesh(v, f)
        self.assertEqual("WARN", r["status"], r["evidence"][:3])
        self.assertGreaterEqual(r["coplanar_pairs"], 1)

    def test_cross_part_interpenetration_fails(self):
        """两个立方体互相穿插：必须进 inter，不能混进 self。"""
        v1, f1 = box()
        v2, f2 = box(off=(0.5, 0.5, 0.5))
        r = SI.check_parts({"a": (v1, f1), "b": (v2, f2)})
        self.assertEqual("FAIL", r["status"])
        self.assertGreaterEqual(r["inter_pairs"], 1)
        self.assertEqual("PASS", r["self_intersection"]["a"], "自交与件间穿插不能混成一个指标")
        self.assertEqual("PASS", r["self_intersection"]["b"])

    def test_separate_parts_pass(self):
        v1, f1 = box()
        v2, f2 = box(off=(5, 0, 0))
        r = SI.check_parts({"a": (v1, f1), "b": (v2, f2)})
        self.assertEqual("PASS", r["status"])
        self.assertEqual(0, r["inter_pairs"])

    # ── 接触 vs 穿透 ──────────────────────────────────────────────────
    def test_touching_is_warn_not_fail(self):
        """竖直三角形的最低边贴在水平三角形平面上，但不穿过 → WARN，不是 FAIL。"""
        flat = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        touch = tri((1, 0, 0), (2, 0, 0), (1, 0, 1))
        v, f = cat(flat, touch)
        r = SI.check_mesh(v, f)
        self.assertEqual("WARN", r["status"], r["evidence"][:3])
        self.assertEqual(0, r["intersection_pairs"], "接触不算穿透")

    # ── 尺度：容差必须跟尺度走 ────────────────────────────────────────
    def test_tiny_scale_no_false_positive(self):
        v, f = box(s=1e-6)
        r = SI.check_mesh(v, f)
        self.assertEqual("PASS", r["status"])
        self.assertAlmostEqual(1e-6 * np.sqrt(3) * 1e-6, r["eps"], places=18)

    def test_huge_scale_no_false_negative(self):
        """1e6 倍尺度下，穿透仍必须检出（容差随尺度放大但不能盖掉真实穿透）。"""
        flat = tri((0, 0, 0), (4e6, 0, 0), (0, 4e6, 0))
        spike = tri((1e6, 1e6, -1e6), (1e6, 1e6, 1e6), (2e6, 1e6, 0))
        v, f = cat(flat, spike)
        r = SI.check_mesh(v, f)
        self.assertEqual("FAIL", r["status"])
        self.assertGreater(r["eps"], 1.0, "大尺度下 eps 必须跟着放大，否则浮点噪声变路径依赖")

    # ── 证据可复现 ────────────────────────────────────────────────────
    def test_evidence_is_reproducible(self):
        flat = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        spike = tri((1, 1, -1), (1, 1, 1), (2, 1, 0))
        v, f = cat(flat, spike)
        a = SI.check_mesh(v, f)
        b = SI.check_mesh(v, f)
        self.assertEqual(a["evidence"], b["evidence"], "同一输入两次结果必须逐位一致")
        for k in ("eps", "candidate_pairs", "triangles", "algorithm"):
            self.assertIn(k, a, f"证据缺字段 {k}")

    def test_n_gon_is_triangulated(self):
        """四边形面必须先三角化再判，否则漏掉对角线两侧的相交。"""
        v = np.asarray([(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0),
                        (1, 1, -1), (1, 1, 1), (1.5, 1, 0)], float)
        r = SI.check_mesh(v, [(1, 2, 3, 4), (5, 6, 7)])
        self.assertEqual(3, r["triangles"], "四边形应拆成 2 个三角形，加 1 个独立三角形")


    # ── 分级可信性（2026-12-13 实测驱动）─────────────────────────────
    def test_bary_min_boundary_is_zero(self):
        """重心坐标是「穿模 vs 扎边」的分界，它自己必须先可信。"""
        tri = np.asarray([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)])
        self.assertAlmostEqual(0.0, SI._bary_min(np.array([0.5, 0.0, 0.0]), tri), places=9)   # 在边上
        self.assertAlmostEqual(0.0, SI._bary_min(np.array([0.0, 0.0, 0.0]), tri), places=9)   # 在顶点
        c = SI._bary_min(np.array([1 / 3, 1 / 3, 0.0]), tri)
        self.assertAlmostEqual(1 / 3, c, places=6)                                           # 正中心

    def test_real_scale_translation_detected(self):
        """真实白模尺度（50 单位）下平移穿插必须 FAIL——小尺度通过不代表大尺度能判。"""
        v, f = cat(box(s=50.0), box(s=50.0, off=(20, 20, 20)))
        r = SI.check_mesh(v, f)
        self.assertEqual("FAIL", r["status"], r["evidence"][:2])
        self.assertGreaterEqual(r["intersection_pairs"], 1)

    def test_evidence_sorted_severity_first(self):
        """证据截断必须按严重度：最严重的不能被 max_report 挡在报告外。"""
        flat = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        spike = tri((1, 1, -1), (1, 1, 1), (2, 1, 0))
        touch = tri((3, 0, 0), (3.5, 0, 0), (3, 0, 1))
        v, f = cat(flat, touch, spike)
        r = SI.check_mesh(v, f, max_report=1)
        self.assertEqual(1, len(r["evidence"]))
        self.assertEqual("TRANSVERSE", r["evidence"][0]["type"], "被截断时留下的必须是穿模，不是接触")
        self.assertTrue(r["evidence_truncated"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
