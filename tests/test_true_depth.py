# -*- coding: utf-8 -*-
"""selfint_true_depth / core.si_geom 的确定性夹具测试。

覆盖：
  · 绕数：闭合单位立方体内=1、外=0，且与 bone_solid.solid_angle 同式
  · 最近点距离：到立方体壳面最近的顶点（立方体中心→1 单位）
  · 真深度：三角形顶点扎进封闭立方体，true_w_mm 等于到壳面最近距离（×1000）
  · 盲区与补采：大三角穿过立方体但 6 顶点全在外 → samples=vertices 得 0，
    samples=full 用面心补采量到 >0（锁定假阴性边界）
  · 输出文件与 summary 指纹字段
"""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "part"))

from core import si_geom  # noqa: E402
from mesh import mesh_selfint_true_depth as TD  # noqa: E402


# 外向立方体：mm 坐标（模型单位是米 → 乘 0.001 写入）
_MM = 0.001
_CUBE_V = [(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0),
           (0, 0, 20), (20, 0, 20), (20, 20, 20), (0, 20, 20)]
_CUBE_F = [(1, 3, 2), (1, 4, 3), (5, 6, 7), (5, 7, 8),
           (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
           (3, 4, 8), (3, 8, 7), (4, 1, 5), (4, 5, 8)]


def _write_obj(path, verts_mm, faces):
    with open(path, "w", encoding="utf-8") as f:
        for x, y, z in verts_mm:
            f.write("v %.6f %.6f %.6f\n" % (x * _MM, y * _MM, z * _MM))
        for face in faces:
            f.write("f " + " ".join(str(i) for i in face) + "\n")


def _cube_arrays():
    V = np.asarray(_CUBE_V, float) * _MM
    faces = [[i - 1 for i in f] for f in _CUBE_F]
    tris = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    return V, faces, tris


class T(unittest.TestCase):
    def _obj_with(self, extra_verts_mm, extra_faces):
        d = tempfile.mkdtemp(prefix="td_")
        p = os.path.join(d, "syn.obj")
        _write_obj(p, _CUBE_V + list(extra_verts_mm), _CUBE_F + list(extra_faces))
        return p

    # ── 原语 ──────────────────────────────────────────────────────────
    def test_winding_cube_inside_outside(self):
        V, _, tris = _cube_arrays()
        pts = np.asarray([[10, 10, 10], [25, 10, 10]], float) * _MM
        w = si_geom.winding_numbers(pts, V, tris)
        self.assertAlmostEqual(1.0, w[0], 4, "闭合外向立方体内 w=1")
        self.assertAlmostEqual(0.0, w[1], 4, "体外 w=0")
        # 与 bone_solid.solid_angle 同式互校
        from bone import bone_solid as BS
        p = pts[0]
        omega = sum(BS.solid_angle(V[t[0]] - p, V[t[1]] - p, V[t[2]] - p) for t in tris)
        self.assertAlmostEqual(w[0], omega / (4.0 * np.pi), 6)

    def test_closest_dists_cube_center(self):
        V, _, tris = _cube_arrays()
        p = np.asarray([[10, 10, 10]], float) * _MM
        d, j, q, n = si_geom.closest_dists(p, V, tris, chunk=1)
        self.assertAlmostEqual(10.0, d[0] * 1000.0, 4, "中心到壳面最近距离 = 10 mm")
        self.assertTrue(np.allclose(np.abs(n[0]), [[1, 0, 0], [0, 1, 0], [0, 0, 1]][int(np.argmax(np.abs(n[0])))], atol=1e-9))

    def test_ray_parity_and_tri_part_ids(self):
        V, _, tris = _cube_arrays()
        pts = np.asarray([[10, 10, 10], [25, 10, 10]], float) * _MM
        p = si_geom.ray_parity_inside(pts, V, tris)
        self.assertEqual([True, False], p.tolist())
        vc = np.zeros(len(V), dtype=np.int64)
        self.assertEqual([0], sorted(set(si_geom.tri_part_ids(tris, vc, len(V)).tolist())))

    # ── 加速路径与暴力基准逐位一致 ────────────────────────────────────
    def test_closest_dists_pruned_matches_brute(self):
        rng = np.random.default_rng(11)
        V = rng.normal(size=(40, 3))
        T = rng.integers(0, 40, size=(80, 3))
        T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
        P = rng.normal(size=(60, 3))
        # 加几个恰好在顶点/边上的点（最近距离 0、多三角平票）
        P[:4] = V[T[:4, 0]]
        a = si_geom._closest_dists_brute(P, V, T)
        b = si_geom.closest_dists(P, V, T)
        self.assertTrue(np.array_equal(a[1], b[1]), "最近三角下标（含平票）逐位一致")
        self.assertTrue(np.allclose(a[0], b[0], atol=1e-12))
        self.assertTrue(np.allclose(a[2], b[2], atol=1e-12))
        self.assertTrue(np.array_equal(a[3], b[3]))

    def test_bvh_ray_first_hit_matches_brute(self):
        rng = np.random.default_rng(5)
        V = rng.normal(size=(30, 3))
        T = rng.integers(0, 30, size=(50, 3))
        T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
        prep = si_geom.ray_prep(V, T)
        self.assertIn("bvh", prep)
        prep_brute = {k: v for k, v in prep.items() if k != "bvh"}
        O = rng.normal(size=(120, 3))
        D = rng.normal(size=(120, 3))
        D[::9, 0] = 0.0                       # 轴平行射线（dir 分量=0，slab 边界）
        D[1::13] = [0.0, 0.0, 1.0]
        i1, t1 = si_geom.rays_first_hit(prep_brute, O, D, eps=1e-9, chunk=8)
        i2, t2 = si_geom.rays_first_hit(prep, O, D, eps=1e-9)
        self.assertTrue(np.array_equal(i1, i2), "BVH 与全三角粗筛命中同一三角")
        m = i1 >= 0
        self.assertTrue(np.allclose(t1[m], t2[m], atol=1e-12))

    # ── 真深度主行为 ──────────────────────────────────────────────────
    def test_true_depth_vertex_inside_cube(self):
        """三角形一个顶点在立方体中心（距壳面 10 mm），另两点在外。"""
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p = self._obj_with(extra_v, [(9, 10, 11)])
        out = tempfile.mkdtemp(prefix="tdout_")
        r = TD.analyze(p, outdir=out, line_mm=5.0, thresholds=(5.0, 13.0))
        s = r["summary"]
        self.assertGreater(s["pairs"], 0)
        rows = r["rows"]
        best = max(rows, key=lambda x: x["true_depth_w_mm"])
        self.assertAlmostEqual(10.0, best["true_depth_w_mm"], 2, "中心顶点到壳面 = 10 mm")
        self.assertAlmostEqual(10.0, best["true_depth_p_mm"], 2, "奇偶口径同值")
        self.assertGreater(best["old_depth_mm"], 5.0)
        self.assertEqual(s["tool"], "selfint_true_depth")
        self.assertEqual(s["rev"], TD.REV)
        self.assertTrue(s["src_sha16"])
        # 落盘件（含去重埋点 CSV）
        for fn in ("true_depth_pairs.csv", "true_depth_vertices.csv",
                   "true_depth_summary.json", "buried_vertices.csv"):
            self.assertTrue(os.path.exists(os.path.join(out, fn)), fn)
        with open(os.path.join(out, "true_depth_vertices.csv"), encoding="utf-8") as f:
            nv = sum(1 for _ in csv.DictReader(f))
        self.assertGreater(nv, 0)
        with open(os.path.join(out, "true_depth_summary.json"), encoding="utf-8") as f:
            self.assertEqual(TD.TOOL, json.load(f)["tool"])

    def test_buried_table_source_part_and_csv(self):
        """buried_table：按 (顶点,壳) 取最深一行，带源件号/坐标；by_source_target 只数 >最小阈值。"""
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p = self._obj_with(extra_v, [(9, 10, 11)])
        out = tempfile.mkdtemp(prefix="tdout_")
        r = TD.analyze(p, outdir=out, line_mm=5.0, thresholds=(5.0, 13.0))
        s = r["summary"]
        self.assertIn("by_source_target", s["buried_w"])
        self.assertEqual("buried_vertices.csv", s["buried_w"]["rows_csv"])
        with open(os.path.join(out, "buried_vertices.csv"), encoding="utf-8") as f:
            brows = list(csv.DictReader(f))
        self.assertGreater(len(brows), 0)
        top = max(brows, key=lambda x: float(x["dist_mm"]))
        self.assertAlmostEqual(10.0, float(top["dist_mm"]), 2)
        self.assertGreaterEqual(int(top["source_part"]), 0)
        self.assertEqual(int(top["target_shell"]), 0, "埋入立方体壳 0")
        self.assertAlmostEqual(10.0, float(top["x_mm"]), 1, "埋入顶点坐标 = (10,10,10) mm")

    def test_warm_cache_matches_cold_after_displacement(self):
        """试件复用：只有位移顶点与位移壳失效，其余查询复用缓存，结果与冷算逐字段相同。"""
        V0, _faces, cube_tris = _cube_arrays()
        plate = np.asarray([[12, 3, 3], [12, 7, 3], [12, 3, 7]], float) * _MM
        V = np.vstack([V0, plate])
        tris = np.vstack([cube_tris, [[8, 9, 10]]])
        tri_part = np.asarray([0] * 12 + [1], dtype=np.int64)
        pairs = [dict(face_a=0, face_b=12, part_a=0, part_b=1, old_depth_mm=8.0),
                 dict(face_a=4, face_b=12, part_a=0, part_b=1, old_depth_mm=9.0)]
        cache0 = {}
        TD.measure_pairs(V, tris, tri_part, pairs, cache_out=cache0)
        V1 = V.copy()
        V1[8:11, 0] += 0.002                       # 试件：把薄片整体沿 +x 推 2 mm
        cold_rows, cold_vr = TD.measure_pairs(V1, tris, tri_part, pairs)
        warm_rows, warm_vr = TD.measure_pairs(
            V1, tris, tri_part, pairs, warm_cache=cache0,
            stale_verts={8, 9, 10}, stale_targets={1})
        self.assertEqual(cold_rows, warm_rows)
        self.assertEqual(cold_vr, warm_vr)
        st = {}
        TD.measure_pairs(V, tris, tri_part, pairs, warm_cache=cache0,
                         stale_verts=set(), stale_targets={0}, cache_stats=st)
        self.assertGreater(st["hits"], 0, "未失效壳应命中缓存")
        self.assertGreaterEqual(st["misses"], 0)

    def test_classify_visible_marks_interior_plate_hidden(self):
        """--classify-visible：埋在立方体中心的三角顶点邻接面被立方体挡住 → visible=False。"""
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p = self._obj_with(extra_v, [(9, 10, 11)])
        out = tempfile.mkdtemp(prefix="tdout_")
        r = TD.analyze(p, outdir=out, line_mm=5.0, thresholds=(5.0, 13.0),
                       classify_visible=True)
        with open(os.path.join(out, "buried_vertices.csv"), encoding="utf-8") as f:
            brows = list(csv.DictReader(f))
        top = max(brows, key=lambda x: float(x["dist_mm"]))
        self.assertEqual("False", top["visible"], "体内薄片的面不可见")
        self.assertGreaterEqual(int(top["n_faces"]), 1)
        vg = r["summary"]["buried_w"]["visibility_gt"]
        self.assertIn("5", vg)
        self.assertEqual(0, vg["5"]["visible"])
        self.assertGreaterEqual(vg["5"]["hidden"], 1)
        self.assertIn("strong", vg["5"])
        self.assertIn("strong_exposed", vg["5"])
        self.assertEqual(0.0, float(top["vis_frac"]))
        self.assertEqual("0", top["vis_dirs"])
        self.assertEqual("", top["boundary_mm"], "闭合立方体无边界边 → 留空")
        self.assertEqual(64, r["summary"]["buried_w"]["visibility_cfg"]["dirs"])

    def test_boundary_mm_open_cube_and_near_boundary(self):
        """开口立方体（缺顶面）：体内薄片从顶口漏光 visible=True，boundary_mm 等于到顶口边的距离。"""
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        d = tempfile.mkdtemp(prefix="td_open_")
        p = os.path.join(d, "open.obj")
        faces = [f for i, f in enumerate(_CUBE_F) if i not in (2, 3)] + [(9, 10, 11)]
        _write_obj(p, _CUBE_V + extra_v, faces)
        out = tempfile.mkdtemp(prefix="tdout_")
        r = TD.analyze(p, outdir=out, line_mm=5.0, thresholds=(5.0, 13.0),
                       classify_visible=True)
        with open(os.path.join(out, "buried_vertices.csv"), encoding="utf-8") as f:
            brows = list(csv.DictReader(f))
        top = max(brows, key=lambda x: float(x["dist_mm"]))
        # 到顶口边（z=20 的四条棱）最近距离 = sqrt(10^2+10^2) ≈ 14.14 mm
        self.assertAlmostEqual(14.14, float(top["boundary_mm"]), 1)
        self.assertEqual("True", top["visible"], "顶面开口 → 向上射线漏光")
        vg = r["summary"]["buried_w"]["visibility_gt"]["5"]
        self.assertGreaterEqual(vg["near_boundary"], 1)
        self.assertEqual(0, vg["strong_exposed"], "擦边可见不算强外露")

    def test_full_samples_catches_vertex_blind_spot(self):
        """大三角穿过立方体、三个顶点全在外：顶点采样=0，满采样（面心）>0。"""
        extra_v = [(30, 5, 5), (-10, 5, 5), (5, 25, 5)]   # 面心 (8.33, 6.67, 5) 在立方体内
        p = self._obj_with(extra_v, [(9, 10, 11)])
        rv = TD.analyze(p, outdir=None, line_mm=5.0, write=False, samples="vertices")
        rf = TD.analyze(p, outdir=None, line_mm=5.0, write=False, samples="full")
        self.assertEqual(0.0, max(x["true_depth_w_mm"] for x in rv["rows"]),
                         "6 顶点采样看不到穿孔（已知盲区）")
        mx = max(x["true_depth_w_mm"] for x in rf["rows"])
        self.assertAlmostEqual(5.0, mx, 2, "面心 (8.33,11.67,5) 在 20mm 立方体内，最近壳面 z=0/20 → 5 mm")

    def test_audit_winding_outputs_thresholds(self):
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p = self._obj_with(extra_v, [(9, 10, 11)])
        r = TD.analyze(p, outdir=None, write=False, audit=True)
        au = r["summary"]["audit_winding"]
        self.assertIn("w>0.50", au)
        self.assertIn("w>1.00", au)

    def test_candidate_mode_all_cross_and_prefilter_count(self):
        """候选口径：默认只收旧口径 > line 的对；all_cross 把旧口径 ≤ line 的也收进来并计数。"""
        si = {"diag": 0.1, "triangles": 4, "evidence": [
            {"face_a": 0, "face_b": 2, "depth_rel": 0.10},    # 10 mm > 5
            {"face_a": 1, "face_b": 3, "depth_rel": 0.01},    # 1 mm <= 5
            {"face_a": 0, "face_b": 1, "depth_rel": 0.10},    # 同件，应排除
        ]}
        tri_part = np.asarray([0, 0, 1, 1], dtype=np.int64)
        p_def, m_def = TD.collect_candidates(si, tri_part, 5.0)
        p_old, m_old = TD.collect_candidates(si, tri_part, 5.0, candidate_mode="old_gt_line")
        p_all, m_all = TD.collect_candidates(si, tri_part, 5.0, candidate_mode="all_cross")
        self.assertEqual(2, len(p_def), "默认候选口径固定为 all_cross")
        self.assertEqual("all_cross", m_def["candidate_mode"])
        self.assertTrue(m_def["complete"])
        self.assertFalse(m_def["filter_declared"])
        self.assertEqual(2, m_def["candidates_after_filter"])
        self.assertEqual(1, len(p_old), "旧预过滤必须显式声明")
        self.assertTrue(m_old["filter_declared"])
        self.assertFalse(m_old["complete"])
        self.assertEqual(2, m_old["candidates_before_filter"])
        self.assertEqual(1, m_old["candidates_after_filter"])
        self.assertEqual(2, len(p_all), "all_cross 收齐旧口径在线上下的跨件对")
        self.assertEqual(1, m_all["old_below_line"])
        with self.assertRaises(ValueError):
            TD.analyze(self._obj_with([], []), outdir=None, write=False,
                       candidate_mode="whatever")

    def test_candidate_gate_marks_prefilter_not_formal(self):
        """非 all_cross 或截断的结果：标记 formal_statistics_eligible=False，不得混入正式统计。"""
        si = {"diag": 0.1, "triangles": 4, "evidence": [
            {"face_a": 0, "face_b": 2, "depth_rel": 0.01},
            {"face_a": 1, "face_b": 3, "depth_rel": 0.01},
        ]}
        tp = np.asarray([0, 0, 1, 1], dtype=np.int64)
        pairs, meta = TD.collect_candidates(si, tp, 5.0, candidate_mode="old_gt_line")
        self.assertEqual([], pairs)
        self.assertFalse(meta["complete"])
        self.assertTrue(meta["filter_declared"])
        self.assertEqual(2, meta["candidates_before_filter"])
        self.assertEqual(0, meta["candidates_after_filter"])
        p_all, meta_all = TD.collect_candidates(si, tp, 5.0)
        self.assertEqual(2, len(p_all))
        self.assertTrue(meta_all["complete"])

    def test_incomplete_upstream_cannot_be_formal(self):
        tri_part = np.asarray([0, 1], dtype=np.int64)
        row = {"face_a": 0, "face_b": 1, "depth_rel": 0.1}
        for field, value in (("evidence_truncated", True), ("candidate_overflow", True),
                             ("unprocessed_pairs", 12), ("evidence_defect_count", 1)):
            with self.subTest(field=field):
                pairs, meta = TD.collect_candidates(
                    {"diag": 0.1, "evidence": [row], field: value}, tri_part, 5.0)
                self.assertEqual(len(pairs), 1, "partial data remains usable for diagnostics")
                self.assertFalse(meta["complete"])
                self.assertIn(field, meta["incomplete_reasons"])
        _, meta = TD.collect_candidates(
            {"diag": 0.1, "evidence": [row], "unique_intersections": 2}, tri_part, 5.0)
        self.assertIn("evidence_count_mismatch", meta["incomplete_reasons"])

    def test_cached_evidence_needs_matching_obj_fingerprint(self):
        from tools.geometry import self_intersect
        p = self._obj_with([(10, 10, 10), (30, 10, 10), (10, 30, 10)], [(9, 10, 11)])
        report = self_intersect.check_file(p, max_candidates=None, max_report=10000)
        self.assertEqual(report["src_sha16"], TD._sha16(p))
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "si.json"
            cache.write_text(json.dumps(report))
            good = TD.analyze(p, si_json=cache, write=False)["summary"]["candidate_generation"]
            self.assertTrue(good["formal_statistics_eligible"])
            report["evidence_truncated"] = True
            cache.write_text(json.dumps(report))
            partial = TD.analyze(p, si_json=cache, write=False)["summary"]["candidate_generation"]
            self.assertFalse(partial["formal_statistics_eligible"])
            self.assertIn("evidence_truncated", partial["incomplete_reasons"])
            report.pop("src_sha16")
            cache.write_text(json.dumps(report))
            legacy = TD.analyze(p, si_json=cache, write=False)["summary"]["candidate_generation"]
            self.assertFalse(legacy["formal_statistics_eligible"])
            self.assertIn("source_unverified", legacy["incomplete_reasons"])
            report["src_sha16"] = "0" * 16
            cache.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "src_sha16"):
                TD.analyze(p, si_json=cache, write=False)

    def test_mesh_health_flags_nan_and_degenerate(self):
        V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
        T = np.array([[0, 1, 2], [0, 1, 3], [0, 0, 1]], dtype=np.int64)  # 最后一枚零面积
        h = si_geom.mesh_health(V, T)
        self.assertEqual(0, h["nonfinite_vertices"])
        self.assertEqual(1, h["degenerate_tris"])
        V2 = V.copy(); V2[0, 0] = float("nan")
        h2 = si_geom.mesh_health(V2, T[:2])
        self.assertGreaterEqual(h2["nonfinite_vertices"], 1)

    def test_classify_visible_records_explicit_states_and_invariants(self):
        """可见性写出 sampled_visible/sampled_hidden、边界与开口排除状态；守恒不变量通过。"""
        d = tempfile.mkdtemp()
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p = self._obj_with(extra_v, [(9, 10, 11)])
        od = os.path.join(d, "out")
        r = TD.analyze(p, outdir=od, write=True, classify_visible=True, vis_dirs=16)
        s = r["summary"]
        self.assertTrue(s["invariants"]["ok"], s["invariants"]["failed"])
        self.assertTrue(s["candidate_generation"]["complete"])
        self.assertTrue(s["candidate_generation"]["formal_statistics_eligible"])
        for k, c in s["buried_w"]["visibility_gt"].items():
            self.assertEqual(c["total"], c["visible"] + c["hidden"] + c["undetermined"])
            self.assertLessEqual(c["strong_exposed"], c["strong"])
        with open(os.path.join(od, "buried_vertices.csv"), encoding="utf-8") as f:
            rd = list(csv.DictReader(f))
        vis_rows = [x for x in rd if x.get("visibility_status")]
        for x in vis_rows:
            self.assertIn(x["visibility_status"], ("sampled_visible", "sampled_hidden"))
            self.assertIn(x["convergence_status"], ("single_density",))
        self.assertEqual(len(vis_rows), s["buried_w"]["rows_n"])

    def test_undetermined_kept_in_denominator(self):
        """无法判定的点不默认成隐藏：单列 undetermined 且计入 total，守恒仍成立。"""
        brows = [dict(dist_mm=6.0, visible=True, vis_dirs=8, vis_frac=0.125, boundary_mm=50.0),
                 dict(dist_mm=7.0, visible=False, vis_dirs=0, vis_frac=0.0, boundary_mm=50.0),
                 dict(dist_mm=8.0)]      # 未标注可见性
        summ = dict(buried_w=dict(gt={"5": 3, "13": 0}, rows_n=3))
        cls = {"5": dict(total=3, visible=1, hidden=1, undetermined=1, strong=0, strong_exposed=0),
               "13": dict(total=0, visible=0, hidden=0, undetermined=0, strong=0, strong_exposed=0)}
        # 用 analyze 的同一段逻辑复算：这里直接校验 check_invariants 对未标注行的分母口径
        summ["buried_w"]["visibility_gt"] = cls
        inv = TD.check_invariants(summ, brows, (5.0, 13.0))
        self.assertTrue(inv["ok"], inv["failed"])
        cls_bad = {"5": dict(total=2, visible=1, hidden=1, undetermined=0, strong=0, strong_exposed=0),
                   "13": dict(total=0, visible=0, hidden=0, undetermined=0, strong=0, strong_exposed=0)}
        summ["buried_w"]["visibility_gt"] = cls_bad
        self.assertFalse(TD.check_invariants(summ, brows, (5.0, 13.0))["ok"])

    def test_invariants_reject_bad_counts(self):
        summ = dict(buried_w=dict(gt={"5": 3, "13": 5},
                                  visibility_gt={"5": dict(total=2, visible=2, hidden=0, undetermined=0, strong=1, strong_exposed=2)},
                                  rows_n=2),
                    )
        brows = [dict(dist_mm=6.0, visible=True), dict(dist_mm=7.0, visible=True)]
        inv = TD.check_invariants(summ, brows, (5.0, 13.0))
        self.assertFalse(inv["ok"])
        self.assertTrue(any("单调" in x for x in inv["failed"]))
        self.assertTrue(any("strong" in x for x in inv["failed"]))

    def test_adversarial_deep_buried_caught_only_by_all_cross(self):
        """对抗性回归：旧平面口径预过滤会丢的深埋对，all_cross 仍收进并量出 ~10 mm 真深度。"""
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p = self._obj_with(extra_v, [(9, 10, 11)])
        V, faces, tris, _ = si_geom.load_obj_tris(p)
        tp = np.zeros(len(tris), dtype=np.int64)
        tp[12] = 1                     # 立方体 0..11 为件 0，内部三角 12 为件 1
        diag = float(np.linalg.norm(V.max(axis=0) - V.min(axis=0)))
        si = {"diag": diag, "triangles": len(tris), "evidence": [
            {"face_a": 12, "face_b": 0, "depth_rel": 0.0001 / max(diag * 1000.0, 1e-9),
             "pen_depth": 0.0001, "out_depth": 0.0, "position": [0.01, 0.01, 0.01]},
        ]}
        p_old, m_old = TD.collect_candidates(si, tp, 5.0, candidate_mode="old_gt_line")
        p_all, m_all = TD.collect_candidates(si, tp, 5.0)
        self.assertEqual(0, len(p_old), "旧预过滤按平面距离 <= 5 mm 会漏掉")
        self.assertEqual(1, len(p_all), "默认 all_cross 必须收进该对")
        rows, _ = TD.measure_pairs(V, tris, tp, p_all)
        self.assertAlmostEqual(10.0, rows[0]["true_depth_w_mm"], 1)

    def test_buried_vertices_dedup_fanout(self):
        """同一顶点对同一目标壳的多条 pair 只算一次，取最大距离；换目标壳另算；非顶点采样各自算。"""
        vrows = [
            dict(pair=0, side="a", tag="v0", vertex="7", part_other=0, dist_mm=8.0, inside_w=True),
            dict(pair=1, side="b", tag="v1", vertex="7", part_other=0, dist_mm=21.5, inside_w=True),
            dict(pair=2, side="a", tag="v0", vertex="7", part_other=1, dist_mm=6.0, inside_w=True),
            dict(pair=3, side="a", tag="centroid", vertex="", part_other=0, dist_mm=14.0, inside_w=True),
            dict(pair=4, side="a", tag="v0", vertex="8", part_other=0, dist_mm=30.0, inside_w=False),
        ]
        b = TD.buried_vertices(vrows, (5.0, 13.0), "inside_w")
        self.assertEqual(3, b["unique_above_lo"], "顶点7对壳0只一次 + 顶点7对壳1 + 面心")
        self.assertEqual({"5": 3, "13": 2}, b["gt"], "壳0:21.5 与面心14.0 过13；壳1:6.0 只过5")
        self.assertEqual({"0": 2, "1": 1}, b["by_target_shell"])
        self.assertAlmostEqual(21.5, b["max_mm"])
        # analyze 默认候选口径 = all_cross（召回优先）
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        r = TD.analyze(self._obj_with(extra_v, [(9, 10, 11)]), outdir=None, write=False)
        self.assertEqual("all_cross", r["summary"]["candidate_mode"])
        self.assertIn("buried_w", r["summary"])

    def test_shell_audit_flags_open_shell(self):
        """闭合立方体 all_watertight；删一片成为开壳 → boundary_edges=3 并列出该件。"""
        V, _, tris = _cube_arrays()
        tp = np.zeros(len(tris), dtype=np.int64)
        a_closed = TD.shell_audit(tris, tp)
        self.assertTrue(a_closed["all_watertight"])
        self.assertEqual(1, a_closed["n_parts"])
        a_open = TD.shell_audit(tris[:-1], tp[:-1])
        self.assertFalse(a_open["all_watertight"])
        self.assertEqual(3, a_open["nonwatertight"]["0"]["boundary_edges"])
        # 真实 analyze 的 summary 带水密账
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p = self._obj_with(extra_v, [(9, 10, 11)])
        r = TD.analyze(p, outdir=None, write=False)
        sa = r["summary"]["shell_audit"]
        self.assertFalse(sa["all_watertight"], "额外薄片是单三角开壳，必须被标出")
        self.assertTrue(any(v["boundary_edges"] == 3 for v in sa["nonwatertight"].values()))
        self.assertGreaterEqual(sa["n_parts"], 1)

    def test_scale_invariance(self):
        """整体放大 1000 倍（mm→µm 口径的极端）：mm 读数随单位线性走，不因 eps 失效。"""
        extra_v = [(10, 10, 10), (30, 10, 10), (10, 30, 10)]
        p1 = self._obj_with(extra_v, [(9, 10, 11)])
        p2 = p1.replace(".obj", "_big.obj")
        with open(p2, "w", encoding="utf-8") as f:
            for x, y, z in _CUBE_V + extra_v:
                f.write("v %.6f %.6f %.6f\n" % (x * 1000.0, y * 1000.0, z * 1000.0))
            for face in _CUBE_F + [(9, 10, 11)]:
                f.write("f " + " ".join(str(i) for i in face) + "\n")
        r1 = TD.analyze(p1, outdir=None, write=False)
        r2 = TD.analyze(p2, outdir=None, write=False)
        m1 = max(x["true_depth_w_mm"] for x in r1["rows"]) / r1["summary"]["diag_mm"]
        m2 = max(x["true_depth_w_mm"] for x in r2["rows"]) / r2["summary"]["diag_mm"]
        self.assertAlmostEqual(m1, m2, 4, "真深度/对角线 与绝对尺度无关（容差按对角线派生）")


    def test_sheet_depth_crosscheck_distinguishes_no_candidates_from_clean(self):
        # Seam at x=0,20 turns the same box crossing into boundary contacts.
        # The independent interior strip has 1/3 of the sheet area and reaches 10 mm.
        for case, xs, y, expected in [
            ("seam", [-20, 0, 20, 40], 10, "no_candidates"),
            ("contained", [5, 15], 10, "no_candidates"),
            ("outside", [-20, 0, 20, 40], 24, None),
        ]:
            with self.subTest(case=case):
                extra_v = [(x, y, z) for x in xs for z in (5, 15)]
                extra_f = [(9 + 2*i, 11 + 2*i, 12 + 2*i, 10 + 2*i)
                           for i in range(len(xs) - 1)]
                p = self._obj_with(extra_v, extra_f)
                with tempfile.TemporaryDirectory() as out:
                    self.assertEqual(0, TD.main([p, "--samples", "full", "--outdir", out,
                                                 "--check-buried-sheets"]))
                    s = json.loads((Path(out) / "true_depth_summary.json").read_text(encoding="utf-8"))
                self.assertTrue(s["candidate_generation"]["complete"])
                self.assertEqual(0, s["pairs"])
                self.assertEqual("no_candidates", s["depth_measurement"]["status"])
                self.assertIsNone(s["depth_measurement"]["sampled_max_mm"])
                check = s["buried_sheet_crosscheck"]
                self.assertEqual("UNVERIFIED" if expected else "OK", check["exec"])
                if expected:
                    pair, = check["pairs"]
                    self.assertEqual(expected, pair["depth_status"])
                    self.assertIsNone(pair["sampled_max_mm"])
                    self.assertAlmostEqual(1.0 if case == "contained" else 1/3,
                                           pair["area_fraction"], delta=0.01)
                else:
                    self.assertEqual([], check["pairs"])

    def test_sheet_depth_crosscheck_distinguishes_vertex_and_face_sampling(self):
        # The same plane/area as the aligned fixture, but not split at the box faces.
        p = self._obj_with([(-20, 10, 5), (-20, 10, 15), (40, 10, 5), (40, 10, 15)],
                           [(9, 11, 12, 10)])
        for samples, status, expected_exec, expected_mm in [
            ("vertices", "no_positive_sample", "UNVERIFIED", None),
            ("full", "sampled_positive", "OK", 10.0),
        ]:
            with self.subTest(samples=samples):
                s = TD.analyze(p, write=False, samples=samples,
                               check_buried_sheets=True)["summary"]
                self.assertGreater(s["pairs"], 0)
                check = s["buried_sheet_crosscheck"]
                self.assertEqual(expected_exec, check["exec"])
                pair, = check["pairs"]
                self.assertEqual(status, pair["depth_status"])
                self.assertEqual(expected_mm, pair["sampled_max_mm"])
                self.assertAlmostEqual(1/3, pair["area_fraction"], delta=0.03)  # 壳面接触点按 g1gate 口径不计埋入

    def test_sheet_depth_crosscheck_keeps_candidate_prefilter_unverified(self):
        p = self._obj_with([(-20, 10, 5), (-20, 10, 15), (40, 10, 5), (40, 10, 15)],
                           [(9, 11, 12, 10)])
        s = TD.analyze(p, write=False, samples="full", line_mm=0.0,
                       candidate_mode="old_gt_line", check_buried_sheets=True)["summary"]
        check = s["buried_sheet_crosscheck"]
        self.assertEqual("UNVERIFIED", check["exec"])
        self.assertEqual("OK", check["area_exec"])
        self.assertEqual(0, check["unmeasured_pairs"])
        self.assertEqual(10.0, check["pairs"][0]["sampled_max_mm"])

    def test_sheet_depth_crosscheck_keeps_untrusted_area_unverified(self):
        p = self._obj_with([(5, 10, 5), (5, 10, 15), (15, 10, 5), (15, 10, 15)],
                           [(9, 11, 12, 10)])
        text = Path(p).read_text()
        Path(p).write_text(text.replace("f 1 3 2\n", "f 1 2 3\n"))
        s = TD.analyze(p, write=False, check_buried_sheets=True)["summary"]
        check = s["buried_sheet_crosscheck"]
        self.assertEqual("UNVERIFIED", check["exec"])
        self.assertEqual("UNVERIFIED", check["area_exec"])
        self.assertEqual([], check["pairs"])

    def test_area_depth_fallback_recovers_full_sampling_blind_spot(self):
        for name, xs, y, expectation in [
            ("seam", [-20, 0, 20, 40], 10, 9.583),
            ("contained", [5, 15], 10, 9.792),
            ("outside", [-20, 0, 20, 40], 24, None),
            ("touching", [5, 15], 0, None),
        ]:
            with self.subTest(name=name):
                p = self._obj_with([(x, y, z) for x in xs for z in (5, 15)],
                                   [(9 + 2*i, 11 + 2*i, 12 + 2*i, 10 + 2*i)
                                    for i in range(len(xs) - 1)])
                original = TD.analyze(p, write=False, samples="full",
                                      check_buried_sheets=True)
                with tempfile.TemporaryDirectory() as out:
                    self.assertEqual(0, TD.main([p, "--samples", "full", "--outdir", out,
                                                 "--buried-sheet-depth-fallback"]))
                    summary = json.loads((Path(out) / "true_depth_summary.json").read_text(encoding="utf-8"))
                for key in ("pairs", "depth_measurement", "true_w_max_mm", "true_w_mm",
                            "candidate_generation"):
                    self.assertEqual(original["summary"][key], summary[key])
                check = summary["buried_sheet_crosscheck"]
                if expectation is None:
                    self.assertFalse(any(p.get("area_depth_fallback") for p in check["pairs"]))
                else:
                    pair, = check["pairs"]
                    fallback = pair["area_depth_fallback"]
                    self.assertIsNone(pair["sampled_max_mm"], "不混用两种口径")
                    self.assertEqual("UNVERIFIED", check["exec"], "只补证据，不改变覆盖结论")
                    self.assertGreater(fallback["strict_inside_samples"], 0)
                    self.assertAlmostEqual(expectation, fallback["sampled_lower_bound_mm"], places=3)
                    self.assertLessEqual(fallback["sampled_lower_bound_mm"], 10.0)

    def test_area_depth_fallback_rejects_shifted_boundary_hits(self):
        V, _, tris = _cube_arrays()
        P = np.asarray([[10., 0., 10.], [10., -0.000001, 10.], [10., 10., 10.]]) * _MM
        result = TD._area_sample_depth(P, V[tris])
        self.assertEqual(1, result["strict_inside_samples"])
        self.assertAlmostEqual(10.0, result["sampled_lower_bound_mm"], places=4)
        result = TD._area_sample_depth(P[:2], V[tris])
        self.assertEqual(0, result["strict_inside_samples"])
        self.assertIsNone(result["sampled_lower_bound_mm"])

    def test_area_depth_fallback_does_not_run_for_measured_or_untrusted(self):
        measured = self._obj_with([(-20, 10, 5), (-20, 10, 15), (40, 10, 5), (40, 10, 15)],
                                   [(9, 11, 12, 10)])
        untrusted = self._obj_with([(5, 10, 5), (5, 10, 15), (15, 10, 5), (15, 10, 15)],
                                    [(9, 11, 12, 10)])
        path = Path(untrusted)
        path.write_text(path.read_text().replace("f 1 3 2\n", "f 1 2 3\n"))
        with patch.object(TD, "_area_sample_depth", side_effect=AssertionError("不该补采")):
            for p in (measured, untrusted):
                s = TD.analyze(p, write=False, samples="full",
                               buried_sheet_depth_fallback=True)["summary"]
                check = s["buried_sheet_crosscheck"]
                self.assertFalse(any(r.get("area_depth_fallback") for r in check["pairs"]))
                self.assertEqual("UNVERIFIED" if p == untrusted else "OK", check["exec"])

    def test_area_depth_fallback_budget_and_bad_shell_evidence(self):
        from core import buried_sheet as bs

        indices = np.array([0, 0, 1, 1, 2])
        unsafe = TD._shells_with_bad_depth_evidence({"evidence": [
            dict(face_a=0, face_b=1, type="EDGE_PIERCE"),
            dict(face_a=2, face_b=3, type="CONTACT"),
            dict(face_a=4, face_b=None, type="DEGENERATE_GEOMETRY"),
        ]}, indices)
        self.assertEqual({0, 2}, unsafe)

        def many_positive(_parts, _checks, *, on_positive):
            result = [(0.5, source, 0 if source == 3 else 1, 2, (0, 0, 0))
                      for source in range(3, 13)]
            for _, source, target, _, _ in result:
                on_positive(source, target, (), ())
            return result

        with patch.object(bs, "buried_sheet_rows", side_effect=many_positive), \
             patch.object(TD, "_area_sample_depth", return_value={"sampled_lower_bound_mm": 1.0}) as depth:
            r = TD._buried_sheet_crosscheck({}, [], [], [], "winding", True,
                                            fallback=True, unsafe_shells=unsafe)
            self.assertEqual(TD.AREA_DEPTH_MAX_PAIRS, depth.call_count)
            self.assertEqual("target_shell_evidence_untrusted",
                             r["pairs"][0]["area_depth_fallback"]["status"])
            self.assertEqual("budget_exhausted", r["pairs"][-1]["area_depth_fallback"]["status"])
            depth.reset_mock()
            r = TD._buried_sheet_crosscheck({}, [], [], [], "winding", False, fallback=True)
            depth.assert_not_called()
            self.assertEqual("candidate_evidence_incomplete",
                             r["pairs"][-1]["area_depth_fallback"]["status"])

    def test_depth_report_only_claims_observed_samples(self):
        p = self._obj_with([(10, 10, 10), (30, 10, 10), (10, 30, 10)], [(9, 10, 11)])
        s = TD.analyze(p, write=False)["summary"]
        self.assertNotIn("buried_sheet_crosscheck", s, "交叉检查不应增加默认几何开销")
        self.assertEqual("sampled_positive", s["depth_measurement"]["status"])
        self.assertAlmostEqual(10.0, s["depth_measurement"]["sampled_max_mm"], places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)