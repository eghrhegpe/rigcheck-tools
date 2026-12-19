# -*- coding: utf-8 -*-
"""test_chain_gate_blender.py — chain_gate 切缝多件实跑 + 分类零证据（真 Blender）。

Blender 不在时 SKIP（blender_path.try_find）。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from chain_blender_common import (  # noqa: E402
    ChainBlenderBase, _MAKE_GATE, _MAKE_SEAMS)


class ChainGateBlender(ChainBlenderBase):
    def test_chain_gate_seams_multipart_opening(self):
        """两件共边贴合：摆姿后接缝裂开 → FAIL SEAM + rc 2，并给出裂口长度/面积。"""
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_SEAMS, "mk_seams.py")
            b = Path(tmp) / "seams.blend"
            self._run(tmp, mk, args=[b])
            gate = ROOT / "chain" / "chain_gate.py"
            oj = Path(tmp) / "seams.json"
            _, out = self._run(tmp, gate, blend=b,
                               args=["--totals", "20", "--joints", "6", "--limit", "100",
                                     "--seams", "--seam-mm", "1.0", "--out", oj], expect=2)
            d = json.loads(oj.read_text(encoding="utf-8"))
            self.assertEqual(d["seam_status"], "ok")
            r = d["rows"][0]
            self.assertEqual(r["seam_status"], "ok")
            self.assertEqual(r["seam_n"], 2)                   # 共享边两端点各一对
            self.assertLess(r["seam_rest_max_mm"], 0.01)
            self.assertGreater(r["seam_max_mm"], 1.0)          # 确实裂开
            self.assertGreater(r["seam_open_len_mm"], 0.0)
            self.assertGreater(r["seam_open_area_mm2"], 0.0)
            self.assertIn("SEAM", r["verdict"])
            self.assertTrue(r["verdict"].startswith("FAIL"))
            self.assertIn("FAIL", out)

    def test_chain_gate_short_edge_weight_discontinuity_fails_skin(self):
        """2mm 短边两端挂链首/链尾骨（真实 koharu8k 肩背权重断层形态）：必须 FAIL SKIN + rc2。"""
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_GATE, "mk_gate_stretch.py")
            b = Path(tmp) / "stretch.blend"
            self._run(tmp, mk, args=[b, "stretch"])
            gate = ROOT / "chain" / "chain_gate.py"
            oj = Path(tmp) / "stretch.json"
            _, out = self._run(tmp, gate, blend=b,
                               args=["--totals", "10", "--joints", "6", "--limit", "2.0",
                                     "--out", oj], expect=2)
            d = json.loads(oj.read_text(encoding="utf-8"))
            r = d["rows"][0]
            self.assertEqual(r["verdict"], "FAIL SKIN", r)
            self.assertGreater(r["p999"], 2.0)
            self.assertIn("FAIL SKIN", out)
            # 最坏边定位：2mm 短边是被拉爆的那条，坐标应落在夹具的 (0.05, 0, 0.1) 附近
            we = r["worst_edges"]
            self.assertTrue(we)
            self.assertGreater(we[0]["ratio"], 2.0)
            self.assertAlmostEqual(we[0]["rest_mm"], 2.0, delta=0.2)
            self.assertGreater(we[0]["posed_mm"], we[0]["rest_mm"] * 2.0)
            self.assertLess(abs(we[0]["mid_mm"][0] - 50.0), 10.0)
            self.assertLess(abs(we[0]["mid_mm"][2] - 100.0), 10.0)

    def test_chain_gate_class_without_edges_is_no_evidence(self):
        """skin 有有效边但 cloth 全是极小边：不得整体 PASS，必须报 NO_EVIDENCE(cloth)。"""
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_GATE, "mk_gate_mixed.py")
            b = Path(tmp) / "mixed.blend"
            self._run(tmp, mk, args=[b, "mixed"])
            gate = ROOT / "chain" / "chain_gate.py"
            oj = Path(tmp) / "mixed.json"
            _, out = self._run(tmp, gate, blend=b,
                               args=["--totals", "10", "--joints", "6", "--limit", "100",
                                     "--out", oj], expect=2)
            d = json.loads(oj.read_text(encoding="utf-8"))
            r = d["rows"][0]
            self.assertEqual(r["classes_present"], ["cloth", "skin"])
            self.assertEqual(r["classes_measured"], ["skin"])
            self.assertEqual(r["empty_classes"], ["cloth"])
            self.assertEqual(r["verdict"], "FAIL NO_EVIDENCE(cloth)")
            self.assertIn("cloth", out)


if __name__ == "__main__":
    unittest.main()