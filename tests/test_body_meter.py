# -*- coding: utf-8 -*-
"""test_body_meter.py — 体量测量内核的桩（只测 core，不开 blender、不读资产）

钉五条（每条都对应一个会读错的口径）：
  1) 已知盒子的宽/深/高读数正确，分带数正确（尺子本身准）；
  2) 毫米导出物被认出并换算，换算后再量与原值一致（尺度自检，补「两套尺度混用不报错」）；
  3) 单点飞刺不改稳健宽（p1..p99，不用 max-min），但 bbox 照实报；
  4) 逐带对照：整件 +4 mm 判 CONSISTENT，+8 mm 判 DIVERGED 且 max_dw 读得对；尺度不同判 UNIT_MISMATCH；
  5) 最后一带含上边界（z 正好落在 zmax 的顶点不许漏在带外）。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import numpy as np
from tools.body import body_meter_core as C


def _box(w=0.2, d=0.1, h=1.0, n=201, scale=1.0):
    """z 0..h 的方盒表面采样（分带只看每层的 x/y 极值，表面点足够）。"""
    xs = np.linspace(-w / 2, w / 2, n)
    ys = np.linspace(-d / 2, d / 2, n)
    P = []
    for z in np.arange(0.0, h + 1e-9, 0.005):   # z 要密于分带，否则带内无点会被跳过
        P += [[x, -d / 2, z] for x in xs] + [[x, d / 2, z] for x in xs]
    for z in (0.0, h):
        P += [[-w / 2, y, z] for y in ys] + [[w / 2, y, z] for y in ys]
    return np.array(P, dtype=float) * scale


def t_box_reads():
    V = _box()
    b = C.bbox(V)
    assert abs(b["w"] - 0.2) < 1e-6 and abs(b["d"] - 0.1) < 1e-6, b
    assert abs(b["h"] - 1.0) < 1e-6, b
    assert len(C.slice_profile(V, band=0.01)) == 100, len(C.slice_profile(V, band=0.01))


def t_scale_mm():
    V = _box(scale=1000.0)
    k, label, h_raw = C.detect_scale(V)
    assert label == "mm" and abs(h_raw - 1000.0) < 1e-6, (label, h_raw)
    b = C.bbox(V * k)
    assert abs(b["h"] - 1.0) < 1e-6 and abs(b["w"] - 0.2) < 1e-6, b
    k2, label2, _ = C.detect_scale(_box())
    assert label2 == "m" and k2 == 1.0


def t_spike_robust():
    V = np.vstack([_box(), [[5.0, 0.0, 0.5]]])   # 一根 5 m 外的飞刺
    w = C.slice_profile(V, band=0.01)[50]["w"]
    assert abs(w - 0.2) < 5e-3 and w < 0.25, w   # 稳健宽把它剔掉（分位把单点甩出 1% 外）
    assert abs(C.bbox(V)["w"] - 5.1) < 1e-6      # bbox 照实报，不掩盖


def t_compare_dev():
    A = C.slice_profile(_box(), band=0.01)
    s4 = C.compare_profiles(A, C.slice_profile(_box(w=0.204), band=0.01))[2]
    assert s4["diverged"] == 0 and abs(s4["max_dw"] - 4.0) < 0.6, s4
    assert C.verdict("m", "m", s4) == "CONSISTENT"

    s8 = C.compare_profiles(A, C.slice_profile(_box(w=0.208), band=0.01))[2]
    assert s8["diverged"] > 90 and abs(s8["max_dw"] - 8.0) < 0.6, s8
    assert C.verdict("m", "m", s8).startswith("DIVERGED")

    assert C.verdict("m", "mm", s4).startswith("UNIT_MISMATCH")


def t_top_band_inclusive():
    V = np.vstack([_box(), [[0.0, 0.0, 1.0]]])   # 顶点正好落在 zmax
    p = C.slice_profile(V, band=0.01)
    assert abs(p[-1]["z1"] - 1.0) < 1e-6, p[-1]
    assert p[-1]["n"] >= 1, p[-1]


def t_ratios_figure():
    """头/颈/身：H=1，颈 0.08 宽在 z 0.80–0.85，头 0.16 宽。"""
    P = []
    for z in np.arange(0.0, 1.0, 0.005):
        w = 0.20 if z < 0.80 else (0.08 if z < 0.85 else 0.16)
        P += [[x, 0.0, z] for x in (-w / 2, w / 2)]
    V = np.array(P, dtype=float)
    r = C.ratios(C.slice_profile(V, band=0.01))
    assert abs(r["neck_z"] - 0.80) < 0.02, r
    assert abs(r["r_neck_w"] - 0.5) < 0.05, r
    assert abs(r["r_head_h"] - 0.20) < 0.02, r
    assert abs(r["r_head_wh"] - 0.8) < 0.08, r


def t_orient_width_to_x():
    """臂展放在 y 上的件（宽 y=0.8、深 x=0.2）→ 拧完后 x 是臂展。"""
    V = np.array([[-0.1, -0.4, 0.0], [0.1, 0.4, 0.5], [0.1, -0.4, 1.0], [-0.1, 0.4, 1.0]])
    W, rot = C.orient(V)
    assert rot == 90 and np.ptp(W[:, 0]) > np.ptp(W[:, 1]), (rot, W)
    W2, rot2 = C.orient(np.array([[-0.4, -0.1, 0.0], [0.4, 0.1, 1.0]]))
    assert rot2 == 0
from infrastructure.ci import testkit  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


if __name__ == "__main__":
    raise SystemExit(emit_rc(testkit.sweep(globals(), ok="  PASS {name}", bad="  FAIL {name}: {err}",
                                  err_fmt=str, summary="body_meter 7 项，失败 {fails}")))