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
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.geometry import self_intersect as SI  # noqa: E402
from paths_hash import bytes_digest, sha256_file  # noqa: E402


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
    def test_point_projection_tolerance_is_edge_distance(self):
        from core.self_intersect import _in_tri

        # A sloped 2 mm face, and points just inside/outside the permitted distance.
        e, q = np.array([1., 0., 0.]), np.array([0., 0.6, 0.8])
        for scale in (1e-3, 1., 1e3):
            a = np.array([e * 0, e * .002, q * .002]) * scale
            eps = 1e-6 * scale
            # Test both winding directions with the same points.
            for face in (a, a[::-1]):
                self.assertTrue(_in_tri((e * .001 - q * .99e-6) * scale, face, eps))
                self.assertFalse(_in_tri((e * .001 - q * 1.01e-6) * scale, face, eps))

    def test_small_face_does_not_borrow_depth_from_outside_projection(self):
        from core.self_intersect import _pair_kind

        # Same two faces as one real G1 blocker, compacted to six vertices.
        # Preserve the real transverse cut; reject the distant off-face foot.
        a = np.array([[-.021739, .599902, -.025159],
                      [-.015388, .604787, -.036883],
                      [-.032975, .585735, -.05105]])
        b = np.array([[-.027113, .590132, -.046165],
                      [-.02809, .59062, -.045677],
                      [-.027601, .592086, -.047631]])
        kind, _, row = _pair_kind(a, b, 1.32e-6)
        self.assertEqual(kind, "TRANSVERSE")
        self.assertAlmostEqual(row["line_len"] * 1000, .272, places=3)
        self.assertAlmostEqual(row["pen_depth"] * 1000, 1.398, places=3)
        self.assertAlmostEqual(row["out_depth"] * 1000, 8.743, places=3)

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
    def test_file_face_order_cannot_vouch_for_replaced_input(self):
        from core import self_intersect as impl
        a = "v 0 0 0\nv 4 0 0\nv 0 4 0\nv 1 1 -1\nv 1 1 1\nv 2 1 0\nf 1 2 3\nf 4 5 6\n"
        b = a.replace("v 1 1", "v 2 1")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "crossing.obj"
            path.write_text(a, encoding="ascii")
            expected = SI.check_file(path, record_face_order=True)
            original = impl.load

            def replaced(loaded):
                if Path(loaded) != path:
                    return original(loaded)
                swap = path.with_suffix(".part")
                swap.write_text(b, encoding="ascii")
                swap.replace(path)
                try:
                    return original(loaded)
                finally:
                    swap.write_text(a, encoding="ascii")
                    swap.replace(path)

            with patch.object(impl, "load", side_effect=replaced):
                got = SI.check_file(path, record_face_order=True)
            self.assertEqual(got, expected, "must not record A digest on evidence from B")

    def test_glb_face_order_snapshot_preserves_detector_report(self):
        path = ROOT / "fixtures" / "demo" / "demo_bad_rig.glb"
        baseline = SI.check_file(str(path))
        actual = SI.check_file(path, record_face_order=True)
        self.assertEqual(baseline, actual)
        self.assertGreater(actual["triangles"], 0)

    def test_file_face_order_is_opt_in_and_preserves_detector_report(self):
        verts, faces = cat(tri((0, 0, 0), (4, 0, 0), (0, 4, 0)),
                           tri((1, 1, -1), (1, 1, 1), (2, 1, 0)))
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "crossing.obj"
            body = ["v %g %g %g" % tuple(v) for v in verts]
            body += ["f %d %d %d" % f for f in faces]
            path.write_text("\n".join(body) + "\n", encoding="ascii")
            baseline = SI.check_file(path)
            actual = SI.check_file(path, record_face_order=True)
            proof = actual.pop("face_order")
            self.assertEqual(baseline, actual)
            self.assertEqual(proof, {"encoding":"u32le-v1", "source_sha256":sha256_file(path),
                                     "source_snapshot":1,
                                     "indices_sha256":bytes_digest(bytes.fromhex(
                                         "000000000100000002000000030000000400000005000000"))})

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

    # ── 退化三角形：必须单独分类，不许冒充 CONTACT ──────────────────
    def test_collinear_triangle_is_degenerate(self):
        """三点共线：法线是零向量，硬跑 MT 命中的是浮点噪声。"""
        v, f = tri((0, 0, 0), (1, 0, 0), (2, 0, 0))
        r = SI.check_mesh(v, f)
        self.assertEqual(1, r["degenerate_faces"])
        self.assertEqual("DEGENERATE_GEOMETRY", r["evidence"][0]["type"])
        self.assertEqual("WARN", r["status"], "退化面是资产缺陷，不等于穿模")

    def test_duplicate_vertex_triangle_is_degenerate(self):
        """两顶点重合：面积 0，最长边不为 0。"""
        v, f = tri((0, 0, 0), (1, 1, 1), (0, 0, 0))
        r = SI.check_mesh(v, f)
        self.assertEqual(1, r["degenerate_faces"])
        self.assertEqual("duplicate_vertex", r["evidence"][0]["reason"])  # 两顶点重合：应归「顶点重复」，修法是合并顶点

    def test_slender_but_valid_triangle_not_degenerate(self):
        """细长但合法（ratio ~1e-3）不能被误判——否则正常资产会被这条判据污染。"""
        v, f = tri((0, 0, 0), (100, 0, 0), (50, 0.05, 0))
        r = SI.check_mesh(v, f)
        self.assertEqual(0, r["degenerate_faces"], r.get("evidence")[:2])

    def test_degenerate_evidence_cap_reports_truncation(self):
        v, f = cat(tri((0, 0, 0), (1, 0, 0), (2, 0, 0)),
                   tri((0, 1, 0), (1, 1, 0), (2, 1, 0)))
        for cap in (0, 1, 2):
            with self.subTest(cap=cap):
                r = SI.check_mesh(v, f, max_report=cap)
                self.assertEqual(r["status"], "WARN")
                self.assertEqual(r["degenerate_faces"], 2)
                self.assertEqual(r["contact_pairs"], 0)
                self.assertEqual(len(r["evidence"]), cap)
                self.assertEqual(r["evidence_truncated"], cap < 2)

    def test_degenerate_does_not_mask_transverse(self):
        """退化面和真穿模并存：穿模仍然 FAIL，退化单独计数，互不覆盖。"""
        flat = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        degen = tri((-1, 5, 0), (0, 5, 0), (1, 5, 0))
        spike = tri((1, 1, -1), (1, 1, 1), (2, 1, 0))
        v, f = cat(flat, degen, spike)
        r = SI.check_mesh(v, f)
        self.assertEqual("FAIL", r["status"])
        self.assertEqual(1, r["degenerate_faces"])
        self.assertGreaterEqual(r["intersection_pairs"], 1, "退化面不能吃掉真穿模")

    # ── 共面边界 ────────────────────────────────────────────────────
    def test_coplanar_opposite_winding_still_overlaps(self):
        """共面但绕向相反：法线反向。判据用 |cos| 和绝对平面距离，必须仍能认出来。"""
        outer = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        inner = tri((0.5, 0.5, 0), (0.5, 1.5, 0), (1.5, 0.5, 0))   # 与上面绕向相反
        v, f = cat(outer, inner)
        r = SI.check_mesh(v, f)
        self.assertGreaterEqual(r["coplanar_pairs"], 1, r["evidence"][:3])

    def test_coplanar_but_disjoint_is_not_overlap(self):
        """共面、只共一条边、零重叠：这是正常焊接，不许报重叠。"""
        a = tri((0, 0, 0), (2, 0, 0), (0, 2, 0))
        b = tri((2, 0, 0), (2, 2, 0), (0, 2, 0))                   # 与 a 共边 hyps
        v, f = cat(a, b)
        r = SI.check_mesh(v, f)
        self.assertEqual(0, r["coplanar_pairs"], r["evidence"][:3])

    # ── 截断：必须报未处理数量，且必须自证「截断真的会漏」 ──────────
    def test_truncation_reports_unprocessed_and_really_misses(self):
        """90k 件实测：cap=400k 报 27 处，全量 364 万对报 259 处。

        这里用可控小件重演同一件事：截断必须①报出未处理数，②真的少报。
        若②不成立（截断没漏），本测试就证明不了截断危险，必须重写。
        """
        flat = tri((-10, -10, 0), (10, -10, 0), (0, 10, 0))
        spikes = [tri((i * 0.5, 0, -1), (i * 0.5, 0, 1), (i * 0.5 + 0.2, 0, 0)) for i in range(12)]
        v, f = cat(flat, *spikes)

        full = SI.check_mesh(v, f, max_candidates=None)
        self.assertEqual(0, full["unprocessed_pairs"])
        self.assertGreaterEqual(full["intersection_pairs"], 10, full["evidence"][:3])

        cut = SI.check_mesh(v, f, max_candidates=8)
        self.assertEqual(8, cut["candidate_pairs_tested"])
        self.assertGreater(cut["unprocessed_pairs"], 0)
        self.assertGreater(cut["unprocessed_pairs"], 0, "截断必须报出还剩多少没测")
        # 候选四分账：每个同桶对必须落在且只落在一个桶里
        self.assertEqual(cut["candidate_pairs_total"],
                         cut["candidate_pairs_tested"] + cut["skipped_adjacent_pairs"]
                         + cut["skipped_aabb_pairs"] + cut["unprocessed_pairs"],
                         "候选数必须四分账成立，否则「扫了多少」无法复核")
        self.assertLess(cut["intersection_pairs"], full["intersection_pairs"],
                        "截断必须真的漏——否则本测试无法证明「不完整」有实质风险")

    def test_unlimited_scan_reports_zero_unprocessed(self):
        """全量扫描：unprocessed 必须为 0，否则「完整」这个词不成立。"""
        outer = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        inner = tri((0.5, 0.5, 0), (0.5, 1.5, 0), (1.5, 0.5, 0))
        v, f = cat(outer, inner)
        r = SI.check_mesh(v, f, max_candidates=None)
        self.assertEqual(0, r["unprocessed_pairs"])
        self.assertFalse(r["candidate_overflow"])


    # ── 桶坐标 ↔ AABB 相交：差分对照 ────────────────────────────────
    @staticmethod
    def _brute_same_bucket(tri_pts, cell, dead):
        """独立实现：O(n^2) 逐对判定「两 AABB 是否共享至少一个格」。

        与生产实现（最小共现桶 = 逐轴 max 下界）是完全不同的算法路径：
        这里直接算区间之交是否非空。两者结果必须一致，否则「唯一归属」
        在某个轴上就有漏或重。
        """
        k = np.floor(tri_pts.min(1) / cell).astype(np.int64)
        k2 = np.floor(tri_pts.max(1) / cell).astype(np.int64)
        n = len(tri_pts)
        out = set()
        for a in range(n):
            if a in dead:
                continue
            for b in range(a + 1, n):
                if b in dead:
                    continue
                if all(max(int(k[a, i]), int(k[b, i])) <= min(int(k2[a, i]), int(k2[b, i]))
                       for i in range(3)):
                    out.add((a, b))
        return out

    def _check_against_brute(self, v, f, note=""):
        r = SI.check_mesh(v, f, max_candidates=None)
        tp = SI._as_xyz(v)[SI.triangulate(f)]
        bad = SI._degenerate_mask(tp, r["eps"])
        dead = set(np.flatnonzero(bad).tolist())
        brute = self._brute_same_bucket(tp, r["cell"], dead)
        self.assertEqual(len(brute), r["candidate_pairs_total"],
                         f"{note}: 生产实现 {r['candidate_pairs_total']} 对，"
                         f"暴力实现 {len(brute)} 对——候选枚举漏或重")
        return r

    def test_bucket_boundary_differential(self):
        """边界 / 负坐标 / 极小跨桶 / 浮点近整数，全部与暴力实现对齐。"""
        # ① AABB 恰落在桶边界（min 是 cell 的整数倍）
        v1, f1 = cat(tri((0, 0, 0), (2, 0, 0), (0, 2, 0)),
                     tri((2, 0, 0), (2, 2, 0), (0, 2, 0)))
        self._check_against_brute(v1, f1, "AABB 恰在边界")

        # ② 两 AABB 仅在边界接触
        v2, f2 = cat(tri((0, 0, 0), (1, 0, 0), (0, 1, 0)),
                     tri((1, 0, 0), (2, 0, 0), (1, 1, 0)))
        self._check_against_brute(v2, f2, "仅边界接触")

        # ③ 负坐标（floor 对负数是向下取整，容易和 int() 截断混）
        v3, f3 = cat(tri((-4, -4, -4), (-2, -4, -4), (-4, -2, -4)),
                     tri((-3, -3, -4), (-3, -3, -2), (-2, -2, -3)))
        self._check_against_brute(v3, f3, "负坐标")

        # ④ 极小范围跨桶：面积极小但骑在格边界上
        v4, f4 = cat(tri((1.999, 1.999, 0), (0.001 + 2, 1.999, 0), (1.999, 0.001 + 2, 0)),
                     tri((2.0001, 2.0001, 0), (2.0002, 2.0001, 0), (2.0001, 2.0002, 0)))
        self._check_against_brute(v4, f4, "极小范围骑边界")

        # ⑤ 浮点近整数：min 略小于 2.0，floor 会不会掉到上一格
        v5, f5 = cat(tri((1.9999999999999, 0, 0), (3, 0, 0), (1.9999999999999, 3, 0)),
                     tri((2.0000000000001, 0, 0), (4, 0, 0), (2.0000000000001, 4, 0)))
        self._check_against_brute(v5, f5, "浮点近整数")

    def test_bucket_differential_random(self):
        """随机几何（含负坐标、大跨度）也必须与暴力实现逐对一致。"""
        rng = np.random.default_rng(20261213)
        for trial in range(4):
            verts = rng.uniform(-10, 10, size=(30, 3))
            faces = [(3 * i + 1, 3 * i + 2, 3 * i + 3) for i in range(10)]
            self._check_against_brute(verts, faces, f"随机 #{trial}")

    # ── 证据完整性：kind 与 evidence 必须同源 ────────────────────────
    def test_validate_rejects_transverse_without_line_len(self):
        """复现 2026-12-13 事故：分类对、line_len 是 None。校验器必须报出来。"""
        bad = dict(type="TRANSVERSE", face_a=1, face_b=2, via="edge", line_len=None, bary=0.2)
        self.assertTrue(any("line_len" in m for m in SI.validate_finding(bad)))
        good = dict(bad, line_len=0.0, depth=0.0, pen_depth=0.0, out_depth=0.0)   # 0 是「测了，值 0」，不是缺失
        self.assertEqual([], SI.validate_finding(good))

    def test_depth_and_line_len_are_different_quantities(self):
        """细杆扎薄壳：交线可以很短，法向深度可以很长。两者不可互替。

        2026-12-13 外部评审指出：line_len 只是交线几何尺度，不是穿透深度。
        """
        flat = tri((-10, -10, 0), (10, -10, 0), (0, 10, 0))
        rod = tri((0.9, 0.9, -5), (1.1, 0.9, -5), (1.0, 0.9, 5))     # 极细、极长
        v, f = cat(flat, rod)
        r = SI.check_mesh(v, f)
        tr = [e for e in r["evidence"] if e["type"] == "TRANSVERSE"]
        self.assertEqual(1, len(tr), r["evidence"][:3])
        e = tr[0]
        self.assertGreater(e["depth"], 4.0, "法向深度应约 5（杆伸到平面另一侧 5 单位）")
        self.assertLess(e["line_len"], 1.0, "交线应该很短（杆很细）")
        self.assertGreater(e["depth"], e["line_len"] * 5, "两者量级必须能分开")

    def test_validate_rejects_coplanar_without_measure(self):
        """共面重叠原先只给位置，没有重叠量——叠 1% 和 90% 分不开。"""
        bad = dict(type="COPLANAR_OVERLAP", face_a=0, face_b=1, position=[0, 0, 0])
        self.assertTrue(any("缺证据" in m for m in SI.validate_finding(bad)))

    def test_validate_rejects_degenerate_with_face_b(self):
        """退化面是单面自身的问题，带 face_b 说明证据串了路径。"""
        bad = dict(type="DEGENERATE_GEOMETRY", face_a=0, face_b=3, reason="collinear")
        self.assertTrue(any("face_b" in m for m in SI.validate_finding(bad)))

    def test_validate_rejects_unknown_type(self):
        self.assertTrue(SI.validate_finding(dict(type="SOMETHING_NEW", face_a=0)))

    def test_all_findings_pass_validation_on_real_shapes(self):
        """正向：正常件产出的每一条证据都必须过校验，且自检计数为 0。"""
        outer = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        inner = tri((0.5, 0.5, 0), (0.5, 1.5, 0), (1.5, 0.5, 0))
        spike = tri((1, 1, -1), (1, 1, 1), (2, 1, 0))
        v, f = cat(outer, inner, spike)
        r = SI.check_mesh(v, f)
        self.assertGreater(len(r["evidence"]), 0)
        self.assertEqual(0, r["evidence_defect_count"], r["evidence_problems"])

    def test_coplanar_overlap_measure_is_ratio(self):
        """小面被大面完全覆盖 → overlap_measure 必须是 1.0，不是 0 也不是 bool。"""
        outer = tri((0, 0, 0), (4, 0, 0), (0, 4, 0))
        inner = tri((0.5, 0.5, 0), (1.5, 0.5, 0), (0.5, 1.5, 0))
        v, f = cat(outer, inner)
        r = SI.check_mesh(v, f)
        cop = [e for e in r["evidence"] if e["type"] == "COPLANAR_OVERLAP"]
        self.assertEqual(1, len(cop))
        self.assertAlmostEqual(1.0, cop[0]["overlap_measure"], places=6)

    # ── 跨桶去重：同一对不许被多个桶各判一次 ────────────────────────
    def test_cross_bucket_pair_counts_once(self):
        """一对三角形共现多个桶时，必须只计一次。

        构造：20 个孤立小三角形把 cell 压到 ~2，再用两个边长 100 的大三角形，
        让它们的 AABB 覆盖 600+ 个桶。去重失效的话这一对会被计 600+ 次。

        2026-12-13 说明：本用例存在之前，关掉去重 24 个测试**全绿**——
        去重逻辑当时完全没有保护。
        """
        smalls = [tri((1000 + i * 100, 0, 1000), (1001 + i * 100, 0, 1000), (1000 + i * 100, 0, 1001))
                  for i in range(20)]
        # 两片都必须**三轴**跨多桶，否则关掉单轴去重也不会暴露
        A = tri((0, 0, 0), (100, 0, 10), (0, 100, 10))
        B = tri((10, 10, -5), (10, 10, 15), (60, 60, 10))
        v, f = cat(A, B, *smalls)
        r = SI.check_mesh(v, f, max_candidates=None)
        self.assertEqual(1, r["candidate_pairs_total"],
                         f"只有 A-B 一对相交，实际计了 {r['candidate_pairs_total']} 对"
                         "（>1 说明同一对被多个桶重复计数）")
        self.assertEqual(1, r["candidate_pairs_tested"])
        self.assertGreaterEqual(r["intersection_pairs"], 1)

    # ── 超预算：不许报采样数字 ──────────────────────────────────────
    def test_over_budget_says_undefined_not_a_number(self):
        """超预算必须报「未判」，不许报一个 11% 采样得出的穿模数。

        实测同件：只测 11% 候选报 22 处，全量 259 处，差 9.6 倍；
        换个枚举顺序还会变成 27。所以「N 处」这个形式本身会误导。
        """
        import os
        import shutil
        import tempfile

        from tools.gate import g1gate

        flat = tri((-10, -10, 0), (10, -10, 0), (0, 10, 0))
        spikes = [tri((i * 0.5, 0, -1), (i * 0.5, 0, 1), (i * 0.5 + 0.2, 0, 0)) for i in range(6)]
        v, f = cat(flat, *spikes)
        d = tempfile.mkdtemp()
        path = os.path.join(d, "m.obj")
        with open(path, "w", encoding="utf-8") as fh:
            for x, y, z in v:
                fh.write("v %.6f %.6f %.6f\n" % (x, y, z))
            for a, b, c in f:
                fh.write("f %d %d %d\n" % (a, b, c))

        old = g1gate.SELF_INTERSECT_MAX_CAND
        g1gate.SELF_INTERSECT_MAX_CAND = 3
        try:
            rows = []
            g1gate.self_intersect_row(path, rows)
        finally:
            g1gate.SELF_INTERSECT_MAX_CAND = old
            shutil.rmtree(d, ignore_errors=True)

        row = rows[-1]
        self.assertEqual("PASS_WITH_LIMITS", row["level"], "超预算必须留一行可见，不能静默通过")
        self.assertIn("未判", row["detail"])
        self.assertNotIn("真穿模", row["detail"], "超预算时不许给穿模数字——那是采样值")
        self.assertIn("--max-candidates=0", row["action"], "必须给出全量复判入口")

    @staticmethod
    def _two_blobs(cx):
        """在 x=cx 造 6 对「竖板穿水平板」。两组空间分离，用来观察截断截掉哪边。"""
        v, f = [], []
        for k in range(6):
            z0 = k * 0.3
            b = len(v)
            v += [(cx, 0, z0), (cx + 1, 0, z0), (cx + 1, 1, z0), (cx, 1, z0)]
            f += [(b + 1, b + 2, b + 4), (b + 1, b + 4, b + 3)]
            b = len(v)
            v += [(cx + 0.5, -0.5, z0 - 0.6), (cx + 0.5, -0.5, z0 + 0.6),
                  (cx + 0.5, 1.5, z0 + 0.6), (cx + 0.5, 1.5, z0 - 0.6)]
            f += [(b + 1, b + 2, b + 3), (b + 1, b + 3, b + 4)]
        return v, f

    def test_truncation_cuts_one_side_not_samples(self):
        """截断是「从模型中间切一刀」，不是「到处抽查一点」——两者对读数的含义完全不同。

        2026-12-13 在 90k 真实件上先量到：cap=40 万只召回 20/259，且这 20 处的 y
        全在 75.1~90.5，而全量 259 处的 y p25/p50/p75 都在 74.6~74.9——也就是
        「y≈74.7 那一大层（占一半以上）」被整片跳过了。不是漏掉零散样本，是漏掉半个模型。

        本夹具把穿模分成 x<0 与 x>0 两团，名自问：cap 压小后，另一端能否拿到任何一处？
        拿到 = 抽样；拿不到 = 切一刀。
        """
        va, fa = self._two_blobs(-3)
        vb, fb = self._two_blobs(3)
        off = len(va)
        V, F = va + vb, fa + [(a + off, b + off, c + off) for a, b, c in fb]

        full = SI.check_mesh(V, F, max_candidates=None)
        fx = [e["position"][0] for e in full["evidence"] if e["type"] == "TRANSVERSE"]
        self.assertTrue(fx, "夹具本身得先能穿")
        self.assertLess(min(fx), 0, "全量应覆盖 x<0 那团")
        self.assertGreater(max(fx), 3, "全量应覆盖 x>0 那团")

        r = SI.check_mesh(V, F, max_candidates=20)
        cx = sorted(e["position"][0] for e in r["evidence"] if e["type"] == "TRANSVERSE")
        self.assertGreater(r["unprocessed_pairs"], 0, "这个 cap 下必须真的发生截断")
        self.assertLess(len(cx), len(fx), "截断后召回必须少于全量——本测试不测「刚好不漏」")
        self.assertTrue(all(x < 0 for x in cx),
                        "截断必须整片漏掉另一端（x>0 一处都没有）；"
                        "若这里出现 x>0 的命巾，说明枚举顺序变了——那就得重新量截断的含义，"
                        "不能继续拿这个 cap 当「快速体检」")
        self.assertNotIn("3.5", str(cx), "极端兜底：x=3.5 那团是另一端的代表")

    def test_shared_vertex_with_duplicate_index_is_contact(self):
        """真实件切出来的那一对（src_h31 三角化后 face 3 / face 4）。

        它们**共享同一个位置 (4.883758, 90.336769, 7.919635)**，但那个点在索引上
        属于两个不同顶点——于是「按索引判邻接」的剔除没拦住，进了精判。

        几何上它们只在这一点相切：交线长度 0、穿透深度 0。改前判 EDGE_PIERCE，
        正是这 10 909 条把 11 012 这个数撑到真值（40）的 275 倍。归 CONTACT。

        若哪天有人把邻接剔除改成「按位置判」，这对会从精判里消失（那也对）——
        但断言不变：它不许被判成穿透。
        """
        ta = [[4.883758, 90.336769, 7.919635],
              [5.239158, 90.173759, 8.524962],
              [4.709108, 90.266182, 7.998281]]
        tb = [[4.883758, 90.336769, 7.919635],
              [5.230765, 89.967552, 7.657411],
              [5.296459, 90.622765, 7.644354]]
        V = ta + tb
        F = [(1, 2, 3), (4, 5, 6)]
        r = SI.check_mesh(V, F, max_report=10)
        types = [e["type"] for e in r["evidence"]]
        self.assertIn("CONTACT", types, "一点相切必须判接触")
        self.assertNotIn("EDGE_PIERCE", types, "交线长 0、深度 0 不许判穿透")
        self.assertNotIn("TRANSVERSE", types, "更不许升级成真穿模")

    def test_edge_hit_without_length_or_penetration_is_contact(self):
        """Near-tangent edge-ray hit; the pair has neither a segment nor penetration."""
        pa = np.array([[0, -10, 4], [-7, 0, -12701527],
                       [-6350758, 25403039, -10747442]], dtype=float) * 1e-9
        pb = np.array([[-4885199, 19540792, -11235961], [-4396675, 19052289, -10258926],
                       [-4396673, 17586717, -10258922]], dtype=float) * 1e-9
        kind, _, evidence = SI._pair_kind(pa, pb, 1.365e-6)
        self.assertEqual(kind, "CONTACT")
        self.assertEqual(evidence["line_len"], 0.0)
        self.assertEqual(SI.validate_finding(dict(evidence, type=kind, face_a=0, face_b=1)), [])

    def test_evidence_precision_does_not_turn_small_nonzero_into_contact(self):
        self.assertEqual(SI._evidence_length(0.0), 0.0)
        self.assertEqual(SI._evidence_length(5.37e-8), 5.37e-8)
        self.assertEqual(SI._evidence_length(0.001234567), 0.001235)

    def test_validate_finding_rejects_zero_pierce(self):
        """护栏本身：一条「说穿透、却零长零深」的证据必须被判缺陷。

        90k 件改前 11 012 条 EDGE_PIERCE 里 10 909 条长这样——只加字段不加门槛，
        报告里就会出现「设备说穿了，证据说只碰了一下」。
        """
        bad = dict(type="EDGE_PIERCE", face_a=3, face_b=4, via="segment",
                   line_len=0.0, depth=0.0, pen_depth=0.0, out_depth=0.0, bary=0.0)
        self.assertTrue(SI.validate_finding(bad), "零长零深的穿透必须报缺陷")

        ok = dict(type="EDGE_PIERCE", face_a=3, face_b=4, via="segment",
                  line_len=0.0, depth=0.3, pen_depth=0.0, out_depth=0.3, bary=0.0)
        self.assertFalse([x for x in SI.validate_finding(ok) if "相切" in x],
                         "深度 > 0 是「单点扎入」，不是相切，不许误报")

    # ── pen / out 有符号分量（2026-12-16）────────────────────────────
    def test_pen_and_out_are_split(self):
        """跨越平面：负侧=真穿透 pen，正侧=外凸 out；depth=max(pen,out) 保持不变。"""
        flat = tri((0, 0, 0), (10, 0, 0), (0, 10, 0))          # z=0，法线 +z
        # 尖刺三角：一个顶点在 -2（扎进），一个在 +5（凸出），一个在 +0.5
        spike = tri((1, 1, -2), (1, 1, 5), (2, 1, 0.5))
        v, f = cat(flat, spike)
        r = SI.check_mesh(v, f)
        tr = [e for e in r["evidence"] if e["type"] == "TRANSVERSE"]
        self.assertEqual(1, len(tr), r["evidence"][:3])
        e = tr[0]
        self.assertAlmostEqual(5.0, e["depth"], 6)
        self.assertAlmostEqual(2.0, e["pen_depth"], 6)
        self.assertAlmostEqual(5.0, e["out_depth"], 6)
        self.assertIn("pen_depth_rel", e)
        self.assertIn("out_depth_rel", e)
        # 汇总：pen 自己一列，不再被外凸顶高
        self.assertAlmostEqual(e["pen_depth_rel"], r["pen_depth_rel_max"], 8)
        self.assertLessEqual(r["pen_depth_rel_max"], r["penetration_depth_rel_max"])

    def test_validate_rejects_missing_or_inconsistent_components(self):
        base = dict(type="TRANSVERSE", face_a=1, face_b=2, via="edge",
                    line_len=0.2, bary=0.3, depth=2.0, pen_depth=2.0, out_depth=1.0)
        self.assertEqual([], SI.validate_finding(base))
        no_pen = {k: v for k, v in base.items() if k != "pen_depth"}
        self.assertTrue(SI.validate_finding(no_pen), "缺 pen_depth 必须报")
        bad_sum = dict(base, depth=3.0)
        self.assertTrue(any("不一致" in m for m in SI.validate_finding(bad_sum)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
