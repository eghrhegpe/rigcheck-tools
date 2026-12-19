# -*- coding: utf-8 -*-
"""test_chain_gap_blender.py — chain_gap 归一化尺度/空间/左右/零证据（真 Blender）。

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
    _MAKE_GATE, _MAKE_GAP, _MAKE_OTHER, _MAKE_WHOLE, _MAKE_COV, _MAKE_SCAN, _MAKE_BONES, _RUN_BONES)


class ChainGapBlender(ChainBlenderBase):
    def test_chain_gap_scale_space_side_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_GAP, "mk_gap.py")
            fullb = Path(tmp) / "full.blend"
            missb = Path(tmp) / "miss.blend"
            noneb = Path(tmp) / "none.blend"
            self._run(tmp, mk, args=[fullb, "full"])
            self._run(tmp, mk, args=[missb, "missing_foot"])
            self._run(tmp, mk, args=[noneb, "none"])
            other = self._script(tmp, _MAKE_OTHER, "mk_other.py")
            otherb = Path(tmp) / "other.blend"
            self._run(tmp, other, args=[otherb])
            gap = ROOT / "chain" / "chain_gap.py"
            # 左右沿 X 轴分开、网格对象世界空间：仍判 L 侧且 OK
            oj = Path(tmp) / "g1.json"
            _, out = self._run(tmp, gap, args=["--blend", fullb, "--json", oj], expect=0)
            d = json.loads(oj.read_text(encoding="utf-8"))
            self.assertEqual(d["verdict"], "OK")
            self.assertEqual(d["rows"][0]["part"], "legskin")
            self.assertEqual(d["rows"][0]["side"], "L")
            self.assertEqual(set(d["rows"][0]["want"]),
                             {"DEF-thigh.L", "DEF-shin.L", "DEF-foot.L"})
            # 形态像长件但远离腿链的 armbox：必须进 excluded（带原因），不能当成空 want 的 OK 行
            self.assertEqual([r["part"] for r in d["rows"]], ["legskin"])
            ex = {r["part"]: r["why"] for r in d["excluded"]}
            self.assertIn("armbox", ex)
            self.assertIn("无腿链骨匹配", ex["armbox"])
            # 缺 foot 权重 → FAIL rc 2
            _, out = self._run(tmp, gap, args=["--blend", missb], expect=2)
            self.assertIn("VERDICT FAIL", out)
            self.assertIn("DEF-foot.L", out)
            # 没有任何权重的肢体件 → FAIL（不是 OK）
            _, out = self._run(tmp, gap, args=["--blend", noneb], expect=2)
            self.assertIn("VERDICT FAIL", out)
            # 会话里已打开 other.blend，但显式 --blend full.blend 必须切过去
            oj2 = Path(tmp) / "g2.json"
            _, out = self._run(tmp, gap, blend=otherb, args=["--blend", fullb, "--json", oj2], expect=0)
            d2 = json.loads(oj2.read_text(encoding="utf-8"))
            self.assertEqual(d2["rows"][0]["part"], "legskin")

    def test_chain_gap_wide_leg_part_not_missed(self):
        # 真实 lenag6t3 的 leg_L_material：span=0.386H、lat=0.121H（超旧 0.084H 横向阈值），
        # 但 lat/span=0.31 明显是腿件；必须进入覆盖判定（旧版直接排除 → NO_EVIDENCE 假阴性）
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_GAP, "mk_gap.py")
            b = Path(tmp) / "wide.blend"
            self._run(tmp, mk, args=[b, "wide"])
            gap = ROOT / "chain" / "chain_gap.py"
            oj = Path(tmp) / "wide.json"
            _, out = self._run(tmp, gap, args=["--blend", b, "--json", oj], expect=0)
            d = json.loads(oj.read_text(encoding="utf-8"))
            self.assertEqual(d["verdict"], "OK")
            self.assertEqual([r["part"] for r in d["rows"]], ["legskin"])
            self.assertEqual(set(d["rows"][0]["want"]),
                             {"DEF-thigh.L", "DEF-shin.L", "DEF-foot.L"})

    def test_chain_gap_whole_body_not_treated_as_limb(self):
        # 真实 flow_matsuri2 的整身件：高 0.95H、lat/span 小，会被细长度通道误当腿件；
        # 必须按「整身」排除 → NO_EVIDENCE rc2，而不是拿整件均值判缺链
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_WHOLE, "mk_whole.py")
            b = Path(tmp) / "whole.blend"
            self._run(tmp, mk, args=[b])
            gap = ROOT / "chain" / "chain_gap.py"
            _, out = self._run(tmp, gap, args=["--blend", b], expect=2)
            self.assertIn("VERDICT NO_EVIDENCE", out)
            self.assertIn("SKIP wholebody", out)
            self.assertIn("整身", out)

    def test_chain_gap_missing_side_is_not_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_GAP, "mk_gap.py")
            b = Path(tmp) / "left_only.blend"
            self._run(tmp, mk, args=[b, "left_only"])
            gap = ROOT / "chain" / "chain_gap.py"
            oj = Path(tmp) / "lonely.json"
            _, out = self._run(tmp, gap, args=["--blend", b, "--json", oj], expect=2)
            d = json.loads(oj.read_text(encoding="utf-8"))
            self.assertEqual(d["missing_sides"], ["R"])
            self.assertEqual(d["verdict"], "FAIL")
            self.assertEqual([r["part"] for r in d["rows"]], ["legskin"])
            self.assertIn("缺少腿链骨侧", out)

    def test_chain_gap_no_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = self._script(tmp, _MAKE_OTHER, "mk_other.py")
            ob = Path(tmp) / "tiny.blend"
            self._run(tmp, other, args=[ob])
            gap = ROOT / "chain" / "chain_gap.py"
            _, out = self._run(tmp, gap, args=["--blend", ob], expect=2)
            self.assertIn("VERDICT NO_EVIDENCE", out)
            self.assertIn("SKIP otherbox", out)

    # ---------------- cov ----------------

if __name__ == "__main__":
    unittest.main()
