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

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "part"))

from core import si_geom  # noqa: E402
import selfint_true_depth as TD  # noqa: E402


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
        # 落盘件
        for fn in ("true_depth_pairs.csv", "true_depth_vertices.csv", "true_depth_summary.json"):
            self.assertTrue(os.path.exists(os.path.join(out, fn)), fn)
        with open(os.path.join(out, "true_depth_vertices.csv"), encoding="utf-8") as f:
            nv = sum(1 for _ in csv.DictReader(f))
        self.assertGreater(nv, 0)
        with open(os.path.join(out, "true_depth_summary.json"), encoding="utf-8") as f:
            self.assertEqual(TD.TOOL, json.load(f)["tool"])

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


if __name__ == "__main__":
    unittest.main(verbosity=2)