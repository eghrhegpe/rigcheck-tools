# -*- coding: utf-8 -*-
"""test_uv_source_gate.py — 源 UV 三档闸门（DIRECT / REPAIR / BLOCK）。"""
import os
import sys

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


def main():
    t_direct(); print("PASS t_direct")
    t_raw_stage_blocked_even_with_clean_metrics(); print("PASS t_raw_stage_blocked_even_with_clean_metrics")
    t_repair_on_moderate_flip_and_cross(); print("PASS t_repair_on_moderate_flip_and_cross")
    t_block_on_high_flip_or_cross(); print("PASS t_block_on_high_flip_or_cross")
    print("4/4 PASS")


if __name__ == "__main__":
    raise SystemExit(main())
