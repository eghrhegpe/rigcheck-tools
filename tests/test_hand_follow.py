# -*- coding: utf-8 -*-
"""hand_follow 纯函数单测：跟随率与判词（不需要 bpy）。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_follow as hf  # noqa: E402


def t_ratio_zero_drive():
    assert hf.ratio(0.01, 0.0001) == 0.0, "分母 <0.2mm 视为未驱动"


def t_ratio_normal_and_clamp():
    assert abs(hf.ratio(0.05, 0.10) - 0.5) < 1e-9
    assert hf.ratio(0.20, 0.10) == 1.0, "跟随率封顶 1"
    assert hf.ratio(-0.10, 0.10) == 0.0, "负值夹到 0"


def t_verdict_fail_when_dead_and_weak():
    assert hf.verdict(0.10, 0.20, 0.0) == "FAIL"


def t_verdict_warn_when_self_moves():
    assert hf.verdict(0.10, 0.20, 1.0).startswith("WARN")


def t_verdict_ok():
    assert hf.verdict(0.30, 0.10, 0.0).startswith("OK")
    assert hf.verdict(0.10, 0.30, 0.0).startswith("OK")


def t_parse_options_defaults_and_overrides():
    assert hf._parse_options({}) == {"side": "R", "part": "", "deg": 30.0,
                                     "grasp_deg": 20.0, "json": None}
    o = hf._parse_options({"side": "L", "part": "arm_L", "deg": "45",
                           "grasp-deg": "15", "json": "r.json"})
    assert o == {"side": "L", "part": "arm_L", "deg": 45.0,
                 "grasp_deg": 15.0, "json": "r.json"}


def t_segment_regions_picks_max_finger_weight():
    from types import SimpleNamespace as NS
    gnames = ["DEF-f1.01.R", "DEF-f2.02.R", "DEF-hand.R"]
    verts = [
        NS(index=0, groups=[NS(group=0, weight=0.5), NS(group=1, weight=0.3)]),
        NS(index=1, groups=[NS(group=0, weight=0.1)]),
        NS(index=2, groups=[NS(group=2, weight=1.0)]),
        NS(index=3, groups=[NS(group=1, weight=0.6)]),
    ]
    r = hf.segment_regions(verts, gnames, ["DEF-f1.01.R", "DEF-f2.02.R"])
    assert r == {".01": [0], ".02": [3], ".03": []}, r


def t_displacement_stats_returns_mm_and_counts():
    import numpy as np
    V0 = np.zeros((4, 3))
    P = np.array([[0.001, 0, 0], [0, 0, 0], [0.002, 0, 0], [0, 0, 0]], float)
    out = hf.displacement_stats(P, V0, {".01": [0, 1], ".02": [2, 3]})
    assert out[".01"] == (0.5, 0.95, 2)
    assert out[".02"] == (1.0, 1.9, 2)
    assert out["all"][2] == 4


def t_apply_follow_metrics_fills_ratios_and_verdict():
    res = {"down": {".02": (30.0, 30.0, 3)}, "up": {".02": (15.0, 15.0, 3)},
           "self": {".02": (0.0, 0.0, 3)}}
    g = {".01": (10.0, 10.0, 3), ".02": (20.0, 20.0, 3), ".03": (40.0, 40.0, 3)}
    hf.apply_follow_metrics(res, [0.12, 0.12], g)
    assert res["follow_down"] == 0.25 and abs(res["follow_up"] - 0.125) < 0.011
    assert res["grasp_ratio"] == 0.5 and res["verdict"] == "FAIL"
    assert res["grasp"] is g

from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))