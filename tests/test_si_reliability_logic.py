# -*- coding: utf-8 -*-
"""数据可靠性加固的负控（2026-12-18）：口径要把外凸、事件、位点、容差分开。

钉五件事：
  1. g1gate 深穿按有符号 pen_depth，不把 out_depth 当穿透；旧证据缺 pen 时才回落 depth；
  2. si_split 的 deep_same/deep_cross 是 pen 口径，另给 *_any（历史 max 口径）与 out_only；
  3. 位点 = 空间聚类（复用 si_cluster.cluster_points），不再把面-对事件数说成工作量；
  4. WELD_STUCK 文案点明「0.1mm 量化焊无重合点」，并给 0.5mm 距离焊块数预览；
  5. 结构硬裁 body 默认按胸带+裙带最多件选，同时保留 by_faces 与各定义对照。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()
from tools.gate import g1gate  # noqa: E402
from tools.gate import g1_pick  # noqa: E402
from tools.geometry import self_intersect as SI  # noqa: E402
from si import si_split  # noqa: E402
from mesh import mesh_topology  # noqa: E402


class PenDepthBandTest(unittest.TestCase):
    def test_out_only_is_not_deep(self):
        r = {"evidence": [
            {"face_a": 0, "face_b": 1, "type": "TRANSVERSE",
             "depth": 0.030, "pen_depth": 0.0, "out_depth": 0.030},
        ], "evidence_truncated": False}
        b = g1gate._si_depth_bands(r)
        self.assertEqual(b["deep"], 0, b)
        self.assertEqual(b["out_bulge"], 1, b)
        self.assertEqual(b["out_only"], 1, b)
        self.assertAlmostEqual(b["max_mm"], 0.0, places=6)
        self.assertAlmostEqual(b["max_out_mm"], 30.0, places=4)

    def test_true_penetration_is_deep(self):
        r = {"evidence": [
            {"face_a": 0, "face_b": 1, "type": "TRANSVERSE",
             "depth": 0.030, "pen_depth": 0.025, "out_depth": 0.030},
        ], "evidence_truncated": False}
        b = g1gate._si_depth_bands(r)
        self.assertEqual(b["deep"], 1, b)
        self.assertAlmostEqual(b["max_mm"], 25.0, places=6)

    def test_legacy_evidence_without_pen_falls_back_to_depth(self):
        r = {"evidence": [
            {"face_a": 0, "face_b": 1, "type": "TRANSVERSE", "depth": 0.020},
        ], "evidence_truncated": False}
        b = g1gate._si_depth_bands(r)
        self.assertEqual(b["deep"], 1, b)

    def test_row_not_blocked_when_only_out_bulge(self):
        fake = {
            "triangles": 100, "status": "FAIL", "candidate_overflow": False,
            "degenerate_faces": 0, "evidence_truncated": False,
            "penetration_depth_rel_max": None, "depth_rel_max": 0.03,
            "evidence": [
                {"face_a": 0, "face_b": 1, "type": "TRANSVERSE", "position": [0, 1, 0],
                 "depth": 0.030, "pen_depth": 0.0, "out_depth": 0.030},
            ],
        }
        checks = []
        with patch.object(SI, "check_file", return_value=fake) as detector, \
                patch.dict(os.environ, {"SKIP_SELF_INTERSECT": ""}):
            g1gate.self_intersect_row("dummy.obj", checks)
        detector.assert_called_once()
        self.assertEqual(detector.call_args.args, ("dummy.obj",))
        row = [c for c in checks if c["code"] == "SELF_INTERSECT"][0]
        self.assertEqual(row["level"], "PASS_WITH_LIMITS", row)
        self.assertEqual(row["exec"], "OK", row)
        self.assertIn("外凸", row["detail"])


class SiSplitSignedTest(unittest.TestCase):
    def _ev(self):
        return [
            {"face_a": 0, "face_b": 1, "type": "TRANSVERSE", "position": [0.0, 0.0, 0.0],
             "depth": 0.030, "pen_depth": 0.0, "out_depth": 0.030},          # 纯外凸 30mm
            {"face_a": 2, "face_b": 3, "type": "TRANSVERSE", "position": [0.0, 0.0, 0.002],
             "depth": 0.025, "pen_depth": 0.025, "out_depth": 0.010},        # 真扎入 25mm，同一位点
            {"face_a": 4, "face_b": 5, "type": "TRANSVERSE", "position": [0.200, 0.0, 0.0],
             "depth": 0.021, "pen_depth": 0.021, "out_depth": 0.0},          # 真扎入 21mm，远处
        ]

    @staticmethod
    def _comp(i):
        return 0 if i in (0, 1, 2, 3, 5) else 1

    def test_depth_summary_separates_pen_and_out(self):
        summ = si_split._depth_summary(self._ev(), self._comp, 1000.0, 0.01, [25.0])
        self.assertEqual(summ["deep_same"], 1, summ)        # 仅 25mm 那条（同件）
        self.assertEqual(summ["deep_cross"], 1, summ)       # 21mm 那条（跨件）
        self.assertEqual(summ["deep_same_any"], 2, summ)    # 30mm 外凸 + 25mm 扎入 → any 口径 2
        self.assertEqual(summ["out_only_same"], 1, summ)    # 仅 30mm 外凸那条

    def test_depth_lines_carry_pen_and_any_columns(self):
        summ = si_split._depth_summary(self._ev(), self._comp, 1000.0, 0.01, [25.0])
        L = summ["depth_lines"][0]
        self.assertEqual(L["same"], sum(1 for e in self._ev()
                                        if e["pen_depth"] * 1000 > 25.0))
        self.assertEqual(L["same"], 0)          # 严格 >：25mm 与 30mm 外凸都不算
        self.assertEqual(L["same_any"], 1)      # max 口径：30mm 同件过线
        self.assertEqual(L["cross"], 0)         # 21mm 未过 25

    def test_sites_cluster_nearby_events(self):
        sites = si_split._site_clusters(self._ev(), radius_mm=12.0, deep_mm=20.0)
        self.assertEqual(sites["count"], 2, sites)
        self.assertEqual(sites["deep_pen_count"], 2, sites)
        self.assertEqual(sites["clusters"][0]["n_events"], 2, sites)
        # 中心用 mm 表示，在原点附近（前两条事件聚一起）
        c = sites["clusters"][0]["center_mm"]
        self.assertLess(abs(c[0]) + abs(c[1]) + abs(c[2]), 5.0)


class WeldToleranceTest(unittest.TestCase):
    def _obj_gap(self, gap_mm):
        g = gap_mm / 1000.0
        txt = (
            "v 0 0 0\nv 0.01 0 0\nv 0.01 0.01 0\nv 0 0.01 0\n"
            f"v {0.01 + g:.6f} 0 0\nv {0.02 + g:.6f} 0 0\nv {0.02 + g:.6f} 0.01 0\nv {0.01 + g:.6f} 0.01 0\n"
            "f 1 2 3 4\nf 5 6 7 8\n"
        )
        d = tempfile.mkdtemp()
        p = os.path.join(d, "gap.obj")
        with open(p, "w", encoding="utf-8") as f:
            f.write(txt)
        return mesh_topology.build(p)

    def test_distance_weld_preview_merges_gap(self):
        topo = self._obj_gap(0.4)
        self.assertEqual(topo.components, 2)
        self.assertEqual(topo.weld_components, 2, "0.1mm 量化焊不该合并 0.4mm 缝")
        self.assertEqual(mesh_topology.weld_components_within(topo, 0.0002), 2)
        self.assertEqual(mesh_topology.weld_components_within(topo, 0.0005), 1)

    def test_weld_stuck_detail_names_quantized_weld_and_preview(self):
        fake_pk = {"components": 120, "weld_components": 120, "dup_verts": 0,
                   "boundary_edges": 0, "nonmanifold_edges": 0, "flip_edges": 0}
        # 直接验证 gate_obj 的 ① 焊接文案需要最小 OBJ；用两个相距 0.4mm 的三角片重复 101 块太繁，
        # 改为构造静态：调用文案生成器（若存在）不必绑实现，这里只查真实 120 块夹具的文案。
        # 复用 tests/test_g1gate.py 的做法：120 个分离四面体
        verts, faces = [], []
        for k in range(120):
            b = len(verts)
            x = k * 0.05
            verts += [(x, 0, 0), (x + 0.01, 0, 0), (x, 0.01, 0), (x, 0, 0.01)]
            faces += [(b + 1, b + 2, b + 3), (b + 1, b + 2, b + 4),
                      (b + 1, b + 3, b + 4), (b + 2, b + 3, b + 4)]
        d = tempfile.mkdtemp()
        p = os.path.join(d, "tetra.obj")
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(["v %.5f %.5f %.5f" % v for v in verts] +
                              ["f " + " ".join(map(str, q)) for q in faces]) + "\n")
        checks, r = g1gate.gate_obj(p)
        row = [c for c in checks if c["code"] == "WELD_STUCK"][0]
        self.assertEqual(row["level"], "BLOCKED")
        self.assertIn("0.1mm", row["detail"])
        self.assertIn("重合顶点", row["detail"])
        self.assertIn("0.5mm", row["detail"], row)
        self.assertIn("weld_components_0p5mm", r["readouts"])
        self.assertEqual(r["readouts"]["weld_components_0p5mm"], 120)


class BodyDefinitionTest(unittest.TestCase):
    def _pk(self):
        # 头/发：面最多但只在高处；躯干：胸带+裙带顶点最多；腿：膝/脚带
        coords = [(0.0, y, 0.0) for y in (0.80, 0.85, 0.90, 0.95)]         # part0 头/发（4）
        coords += [(0.0, y, 0.0) for y in (0.50, 0.52, 0.64, 0.66)] * 3     # part1 躯干（12）
        coords += [(0.0, y, 0.0) for y in (0.25, 0.26, 0.04, 0.05)] * 3     # part2 腿（12）
        coords += [(0.60, 0.70, 0.60)]                                      # 指尖（横向最远）
        # 指尖顶点挂到躯干件上；躯干索引 4..15，腿 16..27，指尖 28
        vc = [0] * 4 + [1] * 12 + [2] * 12 + [1]
        parts = [
            {"faces": 500, "bbox": [0, 0, 0.78, 0.97]},
            {"faces": 300, "bbox": [0, 0, 0.45, 0.75]},
            {"faces": 200, "bbox": [0, 0, 0.0, 0.30]},
        ]
        return {"coords": coords, "vertex_comp": vc, "parts": parts, "up_axis": "Y"}

    def test_default_body_is_chest_skirt_part_and_alts_kept(self):
        st = g1_pick._structure(self._pk())
        self.assertEqual(st["body"], 1, st)
        self.assertEqual(st["body_by_faces"], 0, st)
        self.assertTrue(st["H3_hand_on_body"], st)
        self.assertIn("alts", st)
        self.assertEqual(st["alts"]["by_faces"]["body"], 0)
        self.assertFalse(st["alts"]["by_faces"]["H3_hand_on_body"], st)
        self.assertTrue(st.get("H3_fragile"), "H3 在两种定义下不同，必须标脆弱")
        self.assertFalse(st["H1_body_whole"], st)


if __name__ == "__main__":
    unittest.main(verbosity=2)