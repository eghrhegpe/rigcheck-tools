# -*- coding: utf-8 -*-
"""test_chain_p1_blender.py — chain_gate 证据门禁 / chain_cov 左右与分母 / chain_scan / chain_bones（真 Blender）。

Blender 不在时 SKIP（blender_path.try_find）。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from chain_blender_common import (  # noqa: E402,F401
    ChainBlenderBase, _json_after, _MAKE_PARENT, _RUN_PARENT, _MAKE_PRUNE, _PROBE_BONES,
    _MAKE_GATE, _MAKE_GAP, _MAKE_OTHER, _MAKE_COV, _MAKE_SCAN, _MAKE_BONES, _RUN_BONES)


class ChainP1Blender(ChainBlenderBase):
    def test_chain_gate_evidence_coverage_and_rc(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_GATE, "mk_gate.py")
            goodb, nob = Path(tmp) / "good.blend", Path(tmp) / "noedge.blend"
            self._run(tmp, mk, args=[goodb, "good"])
            self._run(tmp, mk, args=[nob, "noedge"])
            gate = ROOT / "chain" / "chain_gate.py"
            src = gate.read_text(encoding="utf-8")
            self.assertNotIn('filepath="/tmp/chain_gate_rest.glb"', src)     # 固定临时文件已消除
            out_json = Path(tmp) / "gate.json"
            # 正常：6 节全在、网格有效 → PASS + rc 0
            _, out = self._run(tmp, gate, blend=goodb,
                               args=["--totals", "10", "--joints", "6", "--limit", "8.0",
                                     "--out", out_json], expect=0)
            d = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertTrue(d["rows"] and all(r["verdict"] == "PASS" for r in d["rows"]), d["rows"])
            self.assertEqual(d["rows"][0]["joints"], 6)
            self.assertEqual(d["rows"][0]["joints_requested"], 6)
            self.assertAlmostEqual(d["rows"][0]["applied_total_deg"], 10.0, delta=0.5)
            self.assertTrue(d["rows"][0]["pose_ok"])
            self.assertIn("JOINTS_0", d["glb"]["joint_sets"])
            self.assertFalse(d["glb"]["has_joints_1"])
            # --seams 单件：显式报 single_part（不是空字典/假绿），且不因此判 FAIL
            out_j4 = Path(tmp) / "gate4.json"
            _, out4 = self._run(tmp, gate, blend=goodb,
                                args=["--totals", "10", "--joints", "6", "--limit", "8.0",
                                      "--seams", "--out", out_j4], expect=0)
            d4 = json.loads(out_j4.read_text(encoding="utf-8"))
            self.assertEqual(d4["seam_status"], "single_part")
            self.assertEqual(d4["rows"][0]["seam_status"], "single_part")
            self.assertEqual(d4["rows"][0]["verdict"], "PASS")
            # 缺骨：请求 3 节只有 2 节存在 → FAIL COVERAGE + rc 2；总角仍按实际骨均摊=10°（不缩水）
            out_json2 = Path(tmp) / "gate2.json"
            _, out = self._run(tmp, gate, blend=goodb,
                               args=["--totals", "10", "--joints", "6", "--limit", "8.0",
                                     "--bones", "DEF-spine.001,DEF-spine.002,DEF-spine.999",
                                     "--out", out_json2], expect=2)
            d2 = json.loads(out_json2.read_text(encoding="utf-8"))
            r = d2["rows"][0]
            self.assertEqual(r["verdict"], "FAIL COVERAGE", r)
            self.assertEqual(r["joints"], 2)
            self.assertEqual(r["joints_requested"], 3)
            self.assertEqual(r["missing_bones"], ["DEF-spine.999"])
            self.assertAlmostEqual(r["applied_total_deg"], 10.0, delta=0.5)
            # 无有效边零样本 → FAIL NO_EVIDENCE + rc 2
            out_json3 = Path(tmp) / "gate3.json"
            _, out = self._run(tmp, gate, blend=nob,
                               args=["--totals", "10", "--limit", "8.0", "--out", out_json3], expect=2)
            d3 = json.loads(out_json3.read_text(encoding="utf-8"))
            self.assertEqual(d3["rows"], [])
            self.assertIn("FAIL NO_EVIDENCE", out)

    # ---------------- gap ----------------

    def test_chain_cov_side_specific_and_blend_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_COV, "mk_cov.py")
            b = Path(tmp) / "cov.blend"
            self._run(tmp, mk, args=[b])
            cov = ROOT / "chain" / "chain_cov.py"
            _, out = self._run(tmp, cov, blend=b, expect=2)      # 右侧无顶点 → 缺证据 rc 2
            d = _json_after(out, "CHAINJSON")
            L, R = d["sides"]["L"], d["sides"]["R"]
            row = [r for r in L["rows"] if r["pair"] == "DEF-thigh.L|DEF-shin.L"][0]
            self.assertEqual(row["n"], 3)                        # 带内 3 顶点（含无权重顶点）
            self.assertEqual(row["live"], 2)
            self.assertAlmostEqual(row["blend"], 33.3, delta=0.2)    # 分母=全部 3 个带内顶点
            self.assertAlmostEqual(row["covered_pct"], 66.7, delta=0.2)
            self.assertIsNotNone(L["single_pct"])
            self.assertEqual(L["leg_verts"], 7)                  # 8 顶点里 v2 无权重
            self.assertAlmostEqual(L["single_pct"], 85.7, delta=0.2)
            self.assertIsNone(R["single_pct"])                   # 右侧不再复用左侧数据
            self.assertEqual(R["leg_verts"], 0)
            self.assertNotIn("gap", row)                         # 旧 gap(权重比) 改名 wratio
            self.assertIn("wratio", row)

    # ---------------- scan ----------------

    def test_chain_scan_includes_toe_and_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_SCAN, "mk_scan.py")
            b = Path(tmp) / "scan.blend"
            self._run(tmp, mk, args=[b])
            scan = ROOT / "chain" / "chain_scan.py"
            rc, out = self._run(tmp, scan, blend=b, expect=2)
            d = _json_after(out, "CHAINSCAN")
            self.assertIn("toe", d["sides"]["L"])
            self.assertEqual(d["sides"]["L"]["shin"]["verdict"], "CHAIN_BROKEN")
            self.assertEqual(len(d["sides"]["L"]["shin"]["segs"]), 2)
            self.assertEqual(d["sides"]["L"]["shin"]["segs"][1]["v"], 0)

    # ---------------- bones ----------------

    def test_chain_bones_two_phase_parent_auto_space_and_bind(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_BONES, "mk_bones.py")
            b = Path(tmp) / "bones.blend"
            self._run(tmp, mk, args=[b])
            runner = self._script(tmp, _RUN_BONES % str(ROOT), "run_bones.py")
            _, out = self._run(tmp, runner, blend=b, expect=0)
            r = _json_after(out, "RESULT")
            # 两阶段：G01 排在链尾也能被 G02/G03 作父；默认父表自动（分叉不是串联）
            self.assertEqual(r["par"]["G01"], "DEF-root")
            self.assertEqual(r["par"]["G02"], "G01")
            self.assertEqual(r["par"]["G03"], "G01")
            # 世界→骨架局部：世界 x=0.5、骨架对象在 x=0.5 → 局部 x=0
            for n in ("G01", "G02", "G03"):
                self.assertEqual(r["heads"][n][0], 0.0)
            self.assertEqual(r["heads"]["G01"][2], 0.1)
            # roll 朝向：REF z 轴 (1,0,0) 被保留
            self.assertAlmostEqual(abs(r["z2"][0]), 1.0, places=2)
            # 已存在同名骨默认拒绝
            self.assertTrue(r["refused"])
            # 绑定：最近骨段分配、只清形变骨旧权重（pin_mask 保留）、权重和=1
            self.assertEqual(r["counts"], {"G02": 1, "G03": 1})
            self.assertEqual(r["weights"]["0"].get("G02"), 1.0)
            self.assertEqual(r["weights"]["1"].get("G03"), 1.0)
            self.assertEqual(r["weights"]["0"].get("pin_mask"), 0.5)
            self.assertNotIn("DEF-root", r["weights"]["0"])
            self.assertNotIn("DEF-old", r["weights"]["0"])
            self.assertNotIn("DEF-old", r["weights"]["1"])


if __name__ == "__main__":
    unittest.main()
