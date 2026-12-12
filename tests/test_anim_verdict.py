# -*- coding: utf-8 -*-
"""test_anim_verdict.py — 动作判据的"单位与字段映射"测试。

`anim_clip_suite` 里算出来的都是 Blender 单位（米、弧度、度混用），判据层要的是
mm/deg/ratio。这一段最容易出错、又最不容易在 CI 里被抓——所以抽成纯函数单测：
米→毫米的换算、NaN 滑移的处置、无位移时不判反关节，都在这层钉死。
"""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from anim import anim_verdict as AV    # noqa: E402


def call(**kw):
    a = dict(rom={"L": 40.0, "R": 38.0}, bob=0.018, head_disp=0.012, stride=0.52,
             phase_corr=-0.8, knee_fwd=0.006, stance_knee={"L": 20.0, "R": 22.0},
             slip={"L": 0.8, "R": 0.6}, foot_minz={"L": 0.0, "R": 0.001},
             jerk=4.0, p99=1.02)
    a.update(kw)
    return AV.decide(**a)


class Units(unittest.TestCase):
    def test_meters_become_mm(self):
        m = AV.metrics(rom={"L": 40.0, "R": 38.0}, bob=0.018, head_disp=0.012, stride=0.52,
                       phase_corr=-0.8, knee_fwd=0.006, stance_knee={"L": 20.0, "R": 22.0},
                       slip={"L": 0.8, "R": 0.6}, foot_minz={"L": 0.0, "R": 0.001},
                       jerk=4.0, p99=1.02)
        self.assertAlmostEqual(m["bob_mm"], 18.0)
        self.assertAlmostEqual(m["head_disp_mm"], 12.0)
        self.assertAlmostEqual(m["stride_mm"], 520.0)
        self.assertAlmostEqual(m["knee_fwd_mm"], 6.0)
        self.assertAlmostEqual(m["gate_p99"], 1.02)
        self.assertEqual(m["rom_deg_min"], 38.0)


class Decisions(unittest.TestCase):
    def test_ok(self):
        r = call()
        self.assertEqual(r["verdict"], "OK")
        self.assertEqual(r["verdict_class"], "PASS")
        self.assertGreaterEqual(r["score"], 95.0)

    def test_frozen_uses_all_three_low(self):
        r = call(rom={"L": 2.0, "R": 1.0}, bob=0.001, head_disp=0.001)
        self.assertEqual(r["verdict"], "FROZEN")

    def test_no_stride_does_not_trigger_knee_behind(self):
        """原地 idle：stride=0 时 knee_fwd=0 不该被判反关节。"""
        r = call(stride=0.0, knee_fwd=0.0, rom={"L": 8.0, "R": 7.0},
                 phase_corr=0.0, foot_minz={"L": 0.0, "R": 0.0})
        self.assertNotEqual(r["verdict"], "KNEE_BEHIND", r)

    def test_nan_slip_is_skipped_not_missing(self):
        r = call(slip={"L": float("nan"), "R": float("nan")})
        self.assertEqual(r["verdict"], "OK", r)
        self.assertNotIn("missing_metric", r["failure_classes"])

    def test_nan_stance_is_skipped(self):
        r = call(stance_knee={"L": float("nan"), "R": float("nan")})
        self.assertEqual(r["verdict"], "OK", r)

    def test_soft_knee_warns_and_costs_score(self):
        r = call(stance_knee={"L": 45.0, "R": 30.0})
        self.assertEqual(r["verdict"], "WARN")
        self.assertAlmostEqual(r["score"], 95.0, places=6)
        self.assertFalse(r["blocking"])

    def test_gate_wins(self):
        r = call(p99=1.4, knee_fwd=-0.003)
        self.assertEqual(r["verdict"], "GATE")

    def test_criteria_hash_present(self):
        self.assertRegex(call()["criteria_hash"], r"^[0-9a-f]{12}$")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
