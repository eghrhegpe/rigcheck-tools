# -*- coding: utf-8 -*-
"""test_bind_priority.py — 绑定优先级判词纯逻辑（不跑 bpy）。

2026-12-19（锐评整改 P0）：判词必须与业务规则一致——
  - 无 silhouette（S0 未测）→ PRIORITY_UNTESTED（不再是 OK）；
  - 件级 flags（OWNER_OFF / R_OVER / SINGLE_BONE_BIG / DECO_ON_EXTREMITY）→ PRIORITY_FAIL；
  - SHELL_MIXED → PRIORITY_NEEDS_SPLIT；S0 不过 → PRIORITY_BLOCKED（最高优先）。
  - 左右分界用两髋连线（与 bind_sweep 同坐标系），不再用世界 X。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bind import bind_priority as bp


def _row(part="p", tier="P2", flags=None):
    return {"part": part, "tier": tier, "flags": list(flags or [])}


S0_OK = {"ok": True, "fails": [], "threshold": 0.95}
S0_BAD = {"ok": False, "fails": ["REST_IOU"], "threshold": 0.95}


class TestTierOf(unittest.TestCase):
    def test_known_names(self):
        self.assertEqual(bp.tier_of("body_01", 500), "P0")
        self.assertEqual(bp.tier_of("cloth_top_01", 500), "P1")
        self.assertEqual(bp.tier_of("coat_01", 500), "P2")
        self.assertEqual(bp.tier_of("eye_hi", 50), "P4")
        self.assertEqual(bp.tier_of("mystery_01", 60), "P3")


class TestVerdictOf(unittest.TestCase):
    def test_clean_and_s0_ok_is_ok(self):
        self.assertEqual(bp.verdict_of([_row()], S0_OK), "PRIORITY_OK")

    def test_missing_silhouette_is_untested(self):
        self.assertEqual(bp.verdict_of([_row()], {}), "PRIORITY_UNTESTED")

    def test_s0_fail_blocks(self):
        self.assertEqual(bp.verdict_of([_row()], S0_BAD), "PRIORITY_BLOCKED")

    def test_s0_fail_beats_split_and_tier(self):
        rows = [_row(flags=["SHELL_MIXED"]), _row(part="q", tier="P0", flags=["OWNER_OFF"])]
        self.assertEqual(bp.verdict_of(rows, S0_BAD), "PRIORITY_BLOCKED")

    def test_owner_off_is_fail(self):
        self.assertEqual(bp.verdict_of([_row(tier="P0", flags=["OWNER_OFF"])], S0_OK),
                         "PRIORITY_FAIL")

    def test_r_over_is_fail(self):
        self.assertEqual(bp.verdict_of([_row(flags=["R_OVER(1.50>1.00)"])], S0_OK),
                         "PRIORITY_FAIL")

    def test_single_bone_big_is_fail(self):
        self.assertEqual(bp.verdict_of([_row(flags=["SINGLE_BONE_BIG"])], S0_OK),
                         "PRIORITY_FAIL")

    def test_deco_on_extremity_is_fail(self):
        self.assertEqual(bp.verdict_of([_row(tier="P4", flags=["DECO_ON_EXTREMITY"])], S0_OK),
                         "PRIORITY_FAIL")

    def test_shell_mixed_needs_split(self):
        self.assertEqual(bp.verdict_of([_row(flags=["SHELL_MIXED"])], S0_OK),
                         "PRIORITY_NEEDS_SPLIT")


class TestP1Convergence(unittest.TestCase):
    def test_silhouette_without_iou_is_untested_not_blocked(self):
        s0 = bp.s0_of({"threshold": 0.95})
        self.assertEqual(bp.verdict_of([_row()], s0), "PRIORITY_UNTESTED")
        self.assertEqual(bp.s0_label_of(s0), "UNTESTED")
        self.assertEqual(bp.s0_label_of({}), "NO_SILH")
        self.assertEqual(bp.s0_label_of(S0_BAD), "BLOCKED")
        self.assertEqual(bp.s0_label_of(S0_OK), "OK")

    def test_untested_does_not_hide_tier_fail(self):
        s0 = bp.s0_of({"threshold": 0.95})
        self.assertEqual(bp.verdict_of([_row(flags=["OWNER_OFF"])], s0), "PRIORITY_FAIL")

    def test_tier_uses_vertex_count(self):
        self.assertEqual(bp.tier_of("mystery_tiny", 12), "P4")
        self.assertEqual(bp.tier_of("arm_ornament", 80), "P3")
        self.assertEqual(bp.tier_of("flower_01", 100), "P3")
        self.assertEqual(bp.tier_of("arm_skin", 400), "P0")

    def test_optional_input_missing_raises(self):
        self.assertEqual(bp.load_optional_input("", lambda p: {}), {})
        with self.assertRaises(FileNotFoundError):
            bp.load_optional_input("/no/such/response.json", lambda p: {})

    def test_input_record_full_sha(self):
        import tempfile
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"abc"); f.flush()
            rec = bp.input_record(f.name)
            self.assertEqual(len(rec["sha256"]), 64)
            self.assertEqual(rec["path"], os.path.abspath(f.name))
        self.assertIsNone(bp.input_record(""))


class TestS0Of(unittest.TestCase):
    def test_no_silh(self):
        self.assertEqual(bp.s0_of({}), {})
        self.assertEqual(bp.s0_of(None), {})

    def test_good_silhouette(self):
        s0 = bp.s0_of({"rest_iou": 0.99, "t_iou": 0.98, "rest_scale": 1.0, "t_scale": 1.01})
        self.assertTrue(s0["ok"])
        self.assertEqual(s0["fails"], [])

    def test_low_iou_fails(self):
        s0 = bp.s0_of({"rest_iou": 0.70, "t_iou": 0.98, "rest_scale": 1.0})
        self.assertFalse(s0["ok"])
        self.assertIn("REST_IOU", s0["fails"])

    def test_scale_fails(self):
        s0 = bp.s0_of({"rest_iou": 0.99, "t_iou": 0.98, "rest_scale": 1.20, "t_scale": 1.0})
        self.assertFalse(s0["ok"])
        self.assertIn("SCALE", s0["fails"])

    def test_no_iou_keys_is_untested(self):
        s0 = bp.s0_of({"threshold": 0.95})
        self.assertFalse(s0["ok"])
        self.assertTrue(s0.get("untested"))


class TestBorderMix(unittest.TestCase):
    def test_world_x_default(self):
        pts = [(-1, 0, 0), (-0.5, 0, 0), (0.5, 0, 0), (1, 0, 0)]
        mix = bp.border_mix(pts, (1.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        self.assertAlmostEqual(mix, 0.5)

    def test_uses_axis_not_world_x(self):
        # 沿 Y 轴分左右：世界 X 对称但 Y 全在正侧 → 不应该算跨中线
        pts = [(-1, 1, 0), (1, 1, 0), (-1, 2, 0), (1, 2, 0)]
        self.assertAlmostEqual(bp.border_mix(pts, (0.0, 1.0, 0.0), (0.0, 0.0, 0.0)), 0.0)

    def test_midline_shift(self):
        pts = [(0, 0, 0), (0.5, 0, 0), (1.5, 0, 0), (2, 0, 0)]
        self.assertAlmostEqual(bp.border_mix(pts, (1.0, 0.0, 0.0), (1.0, 0.0, 0.0)), 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
