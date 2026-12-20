# -*- coding: utf-8 -*-
"""test_uv_source_gate.py — 源 UV 三档闸门（DIRECT / REPAIR / BLOCK）。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from uv import uv_gate_tier as gt


def _g(**kw):
    d = dict(stage_group="贴图生成", flipped_rate_pct=0.2, cross_chart_rate_pct=0.3,
             bad_charts_rate_pct=0.2)
    d.update(kw)
    return gt.source_gate(**d)


def t_direct():
    r = _g()
    assert r["verdict"] == "DIRECT", r


def t_raw_stage_blocked_even_with_clean_metrics():
    r = _g(stage_group="原始/混元生成源", flipped_rate_pct=0.0)
    assert r["verdict"] == "BLOCK", r


def t_repair_on_moderate_flip_and_cross():
    assert _g(flipped_rate_pct=5.0)["verdict"] == "REPAIR"
    assert _g(cross_chart_rate_pct=1.2)["verdict"] == "REPAIR"
    assert _g(bad_charts_rate_pct=0.6)["verdict"] == "REPAIR"


def t_block_on_high_flip_or_cross():
    assert _g(flipped_rate_pct=12.0)["verdict"] == "BLOCK"
    assert _g(cross_chart_rate_pct=3.0)["verdict"] == "BLOCK"


def t_rates_from_counts_use_face_denominator():
    m = gt.source_gate_metrics(faces=1000, flipped_faces=15, cross_chart_pairs=12, bad_charts=6)
    assert {k: round(v, 6) for k, v in m.items()} == {
        "flipped_rate_pct": 1.5, "cross_chart_rate_pct": 1.2,
        "bad_charts_rate_pct": 0.6}, m
    r = gt.source_gate_from_counts("贴图生成", faces=1000, flipped_faces=15,
                                   cross_chart_pairs=12, bad_charts=6)
    assert r["verdict"] == "REPAIR", r
    assert abs(r["metrics"]["bad_charts_rate_pct"] - 0.6) < 1e-9


def _raises_value_error(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def t_counts_validation():
    for bad in (0, -1):
        assert _raises_value_error(lambda b=bad: gt.source_gate_metrics(b, 0, 0, 0)), bad
    assert _raises_value_error(lambda: gt.source_gate_metrics(100, -1, 0, 0))


def t_threshold_boundaries_are_inclusive():
    # limit=PASS 上界，warn_limit=WARN 上界（含边界）
    assert _g(flipped_rate_pct=2.0)["verdict"] == "DIRECT"
    assert _g(flipped_rate_pct=2.001)["verdict"] == "REPAIR"
    assert _g(flipped_rate_pct=10.0)["verdict"] == "REPAIR"
    assert _g(flipped_rate_pct=10.001)["verdict"] == "BLOCK"
    assert _g(cross_chart_rate_pct=1.0)["verdict"] == "DIRECT"
    assert _g(cross_chart_rate_pct=1.001)["verdict"] == "REPAIR"
    assert _g(cross_chart_rate_pct=2.0)["verdict"] == "REPAIR"
    assert _g(cross_chart_rate_pct=2.001)["verdict"] == "BLOCK"
    assert _g(bad_charts_rate_pct=0.5)["verdict"] == "DIRECT"
    assert _g(bad_charts_rate_pct=0.501)["verdict"] == "REPAIR"
    assert _g(bad_charts_rate_pct=2.5)["verdict"] == "REPAIR"


def t_from_audit_and_mesh():
    assert _raises_value_error(lambda: gt.source_gate_from_audit("贴图生成", {"faces": 10}))
    a = dict(faces=100, flipped_faces=0, cross_chart_pairs=0, bad_charts=0)
    r = gt.source_gate_from_audit("贴图生成", a)
    assert r["verdict"] == "DIRECT", r
    assert r["audit_summary"]["faces"] == 100

    # 干净两三角正方形：semantic_audit → source_gate_mesh 应 DIRECT
    V = np.asarray([(0.05, 0.05, 0), (0.45, 0.05, 0),
                    (0.45, 0.45, 0), (0.05, 0.45, 0)], float)
    VT = np.asarray([(0.05, 0.05), (0.45, 0.05),
                     (0.45, 0.45), (0.05, 0.45)], float)
    F = np.asarray([[0, 1, 3], [1, 2, 3]], dtype=object)
    FT = np.asarray([[0, 1, 3], [1, 2, 3]], dtype=object)
    rm = gt.source_gate_mesh(V, VT, F, FT, "贴图生成", res=256)
    assert rm["verdict"] == "DIRECT", rm
    assert rm["audit"]["faces"] == 2 and rm["audit"]["chart_count"] == 1


def main():
    t_direct(); print("PASS t_direct")
    t_raw_stage_blocked_even_with_clean_metrics(); print("PASS t_raw_stage_blocked_even_with_clean_metrics")
    t_repair_on_moderate_flip_and_cross(); print("PASS t_repair_on_moderate_flip_and_cross")
    t_block_on_high_flip_or_cross(); print("PASS t_block_on_high_flip_or_cross")
    t_rates_from_counts_use_face_denominator(); print("PASS t_rates_from_counts_use_face_denominator")
    t_counts_validation(); print("PASS t_counts_validation")
    t_threshold_boundaries_are_inclusive(); print("PASS t_threshold_boundaries_are_inclusive")
    t_from_audit_and_mesh(); print("PASS t_from_audit_and_mesh")
    print("8/8 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
