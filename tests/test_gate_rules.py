# -*- coding: utf-8 -*-
"""test_gate_rules.py — 九个生产门限的 oracle：新判法必须逐点复现旧字面量。

写法：先跑红（criteria/*.json 与调用点都不存在），再补实现。
每个 case 都是 (criteria, rule, 旧写法, 试探值)。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.registry import limits as L  # noqa: E402

CASES = [
    # 交付自检：身高必须落在 0.5~3.0 m（单件 dimensions 不算，用全件 bbox）
    ("export_assert", "height_min", lambda v: not (0.5 <= v), [0.0, 0.49, 0.5, 1.7]),
    ("export_assert", "height_max", lambda v: not (v <= 3.0), [1.7, 3.0, 3.01]),
    # 网格健康：重复率 ≥50% / 岛边中位 ≤3mm / 三角面顶点比 <1.00 都算 BAD
    ("mesh_health", "dup_rate", lambda v: v >= 0.50, [0.0, 0.49, 0.50, 0.9]),
    ("mesh_health", "med_edge_mm", lambda v: v <= 3, [0.5, 3, 3.1, 10]),
    ("mesh_health", "fv", lambda v: v < 1.00, [0.5, 0.99, 1.00, 2.0]),
    # 姿势复位：全部组 max_mm < 0.05 视为物理没跑
    ("pose_canonical", "sag_max_mm", lambda v: v >= 0.05, [0.0, 0.049, 0.05, 1.0]),
    # 参考叠图抠像：近底色越线两档
    ("ref_overlay", "bg_bad", lambda v: v > 0.15, [0.0, 0.15, 0.16, 0.5]),
    ("ref_overlay", "bg_caution", lambda v: v > 0.08, [0.0, 0.08, 0.09]),
    # 桩绑定：bone heat 覆盖不足一半 → 退回距离权重
    ("rig_stub", "coverage_frac", lambda v: v < 0.5, [0.0, 0.49, 0.5, 0.9]),
    # 影子：边距 <1px 或 sensor_fit 非 VERTICAL → FAIL；旧裁切 ≥5% → DIFF
    ("shot_shadow", "margin_px", lambda v: v < 1, [0, 0.9, 1, 12]),
    ("shot_shadow", "legacy_crop_pct", lambda v: v >= 5, [0, 4.9, 5, 12]),
    # IK 自检：rest 闭合 >0.5mm 说明目标没落在末端骨上
    ("ik_accept", "rest_closure_mm", lambda v: v > 0.5, [0.0, 0.5, 0.501, 5.975]),
    # 快速渲染：z 跨度过小或最低点过高 → 不像站立角色
    ("smart_render", "z_range_m", lambda v: v < 0.1, [0.0, 0.09, 0.1, 1.6]),
    ("smart_render", "z_min_m", lambda v: v > 1.5, [0.0, 1.5, 1.6]),
    # 动作矩阵：膝盖跑到髋-踝连线之后 25mm 以上 → KNEE_BEHIND
    ("anim_matrix", "knee_behind_m", lambda v: v < -0.025, [0.0, -0.024, -0.025, -0.05]),
]


class GateOracle(unittest.TestCase):
    def test_against_old_literals(self):
        for name, rid, old, values in CASES:
            for v in values:
                self.assertEqual(L.over(name, rid, v), old(v), "%s/%s 在 %r 不一致" % (name, rid, v))

    def test_rules_carry_units_and_reasons(self):
        for name, rid, _old, _vals in CASES:
            r = L.rule(name, rid)
            self.assertTrue(r.why, "%s/%s 缺 why（判据必须能自解释）" % (name, rid))
            self.assertTrue(r.unit, "%s/%s 缺 unit" % (name, rid))

    def test_inclusive_terms_are_declared_not_guessed(self):
        # ≥ / ≤ 的边界必须在 term 里显式声明，靠调用方传 inclusive 迟早漏
        self.assertTrue(L.rule("mesh_health", "dup_rate").terms[0].get("incl"))
        self.assertTrue(L.rule("export_assert", "height_min").terms[0].get("incl") is not True)
        self.assertFalse(L.rule("export_assert", "height_max").terms[0].get("incl", False))


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
