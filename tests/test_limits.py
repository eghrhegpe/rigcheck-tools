# -*- coding: utf-8 -*-
"""limits.py 的 oracle：新判法与旧字面量必须逐点同结论，且限值真的从 JSON 来。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.registry import limits as L  # noqa: E402

# (criteria 名, 规则, 旧代码里的字面量判法, 试探值)
ORACLE = [
    ("glb_gate", "multi_skin", lambda v: len(range(v)) > 1, [0, 1, 2, 3]),
    ("glb_gate", "influences", lambda v: v > 4, [0, 3, 4, 5, 8]),
    ("glb_gate", "joints", lambda v: v > 256, [64, 256, 257, 339]),
    ("glb_gate", "anim_keys", lambda v: v <= 2, [0, 1, 2, 3, 60]),
    ("e1_gate", "warn_density", lambda v: v > 20, [0, 20, 21, 40]),
    ("part_join", "shell_share", lambda v: v < 0.8, [0.0, 0.79, 0.8, 0.95]),
    ("hand_accept", "coverage_min", lambda v: v < 0.75, [0.0, 0.74, 0.75, 1.0]),
    ("uv_verdict", "charts", lambda v: v > 200, [1, 200, 201]),
]


class Params(unittest.TestCase):
    def test_param_reads_criteria_coefficient(self):
        from infrastructure.registry import limits as L
        self.assertEqual(L.param("uv_verdict", "dens_p5_min"), 0.80)

    def test_param_unknown_key_raises(self):
        from infrastructure.registry import limits as L
        with self.assertRaises(KeyError):
            L.param("uv_verdict", "nope")


class Oracle(unittest.TestCase):
    def test_against_old_literals(self):
        for name, rid, old, values in ORACLE:
            for v in values:
                self.assertEqual(L.over(name, rid, v), old(v),
                                 "%s/%s 在 %r 上与旧判法不一致" % (name, rid, v))

    def test_state_is_three_tier_where_declared(self):
        self.assertEqual(L.state("hand_accept", "coverage_min", 0.9), "PASS")
        self.assertEqual(L.state("hand_accept", "coverage_min", 0.5), "FAIL")

    def test_limit_comes_from_json_not_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "toy.json"
            p.write_text(json.dumps({"name": "toy", "rules": [
                {"id": "cap", "op": "max", "terms": [{"key": "x", "limit": 7}]}]}), encoding="utf-8")
            self.assertEqual(L.limit("toy", "cap", path=p), 7)
            self.assertFalse(L.over("toy", "cap", 7, path=p))
            self.assertTrue(L.over("toy", "cap", 7.1, path=p))

    def test_unknown_rule_is_hard_error(self):
        with self.assertRaises(KeyError):
            L.limit("glb_gate", "influence")      # 少个 s：必须炸，不能静默放行

    def test_inclusive_boundary_matches_old_ge(self):
        # 旧写法 `n >= 200 and share >= 0.90` 是含边界的，差一个等号就会在整点上翻
        old = lambda n, sh: n >= 200 and sh >= 0.90
        new = lambda n, sh: (not L.over("bind_gate", "dom_verts", n)
                             and L.over("bind_gate", "dom_share", sh))
        for n in (0, 199, 200, 1229):
            for sh in (0.0, 0.89, 0.90, 0.98):
                self.assertEqual(new(n, sh), old(n, sh), "n=%r share=%r" % (n, sh))
        self.assertTrue(L.over("bind_gate", "dom_share", 0.90, inclusive=True))

    def test_tear_pred_params_are_single_source(self):
        P = L.crit("tear_pred").params
        self.assertEqual(P["elong_m"], 0.01)
        self.assertEqual(P["seam_m"], 0.001)
        self.assertEqual((P["ratio_warn"], P["ratio_hard"]), (2.0, 3.0))

    def test_tolerance_has_single_source(self):
        self.assertEqual(L.tol("float32"), 1e-6)
        self.assertEqual(L.tol("exact"), 1e-12)
        self.assertEqual(L.tol("collide"), 1e-4)

    def test_new_gate_oracles(self):
        # 切蹼：旧 `PASS if p95 <= 1.30 else FAIL`
        self.assertFalse(L.over("hand_web_cut", "web_p95", 1.30))
        self.assertTrue(L.over("hand_web_cut", "web_p95", 1.31))
        # T 姿：旧 `OK if gap >= 150`
        self.assertFalse(L.over("rig_build_tpose", "bone_gap", 150.0))
        self.assertTrue(L.over("rig_build_tpose", "bone_gap", 149.9))
        # 拟合残差按原单位（m）比 1.0——口径疑似笔误已写进 criteria 的 why，等价优先
        self.assertFalse(L.over("joints_from_skeleton", "fit_resid", 0.5))
        self.assertTrue(L.over("joints_from_skeleton", "fit_resid", 1.2))
        self.assertTrue(L.over("joints_from_skeleton", "closest", 151))

    def test_anim_min_and_frame_tolerance(self):
        self.assertTrue(L.over("anim_min", "skirt_motion", 0.21))
        self.assertFalse(L.over("anim_min", "skirt_motion", 0.20))
        P = L.crit("anim_min").params
        self.assertEqual(P["clip_need"]["walk_cycle"], 20.0)
        self.assertEqual(P["clip_need"]["__default__"], 5.0)
        self.assertEqual(L.tol("frame"), 1e-3)

    def test_units_survive(self):
        self.assertEqual(L.rule("glb_gate", "joints").unit, "骨")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
