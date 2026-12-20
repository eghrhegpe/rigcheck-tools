# -*- coding: utf-8 -*-
"""test_uv_topology.py — 拓扑底账的四根桩（纯函数，不读资产）

钉住的是 §二十.118 那次翻车：
  1) 闭合四面体：1 壳 / 0 环 / χ=2 / genus 0；
  2) 去掉一面：1 壳 / 1 环 / 周长 = 剩余三角形三边真长和 / χ=1；
  3) 顶点处两扇面互不相邻但整体仍是一壳（蝴蝶结）→ bowtie=1 且 genus 不许打印；
  4) 同一几何缩到 2mm 级，kind 从 OPEN 掉到 PINHOLE——判开口用周长，不用边数。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_topology as T
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def _tetra():
    V = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]], float)
    F = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    return V, F


def t_closed_tetra():
    V, F = _tetra()
    r = T.report(V, F)
    assert r["shells"] == 1, r
    s = r["shell_detail"][0]
    assert s["loops"] == 0 and s["chi"] == 2, s
    assert s["genus_formula"] == 0, s
    assert s["open_u"] == 0.0, s
    assert s["bowtie_verts"] == 0, s


def t_open_tetra_perimeter_is_3d():
    V, F = _tetra()
    r = T.report(V, F[:3])            # 去掉 (1,2,3) → 开口正是它的三条边
    s = r["shell_detail"][0]
    assert s["loops"] == 1 and s["chi"] == 1, s
    want = 3 * 10 * np.sqrt(2)        # 三条边真长，不是 3×平均边长
    assert abs(s["max_loop_u"] - want) < 1e-6, (s["max_loop_u"], want)
    assert abs(s["open_u"] - want) < 1e-6, s
    assert s["kind"] == "OPEN", s


def t_bowtie_vertex_kills_genus():
    # 0 是顶点；扇 A=(0,1,2)、扇 B=(0,3,4)；两扇靠 5 那边的面接成一壳，但在 0 处只共点
    V = np.array([[0, 0, 0], [1, 1, 0], [1, -1, 0],
                  [-1, 1, 0], [-1, -1, 0], [0, 0, 1]], float)
    F = np.array([[0, 1, 2], [0, 3, 4], [1, 2, 5], [3, 4, 5], [2, 5, 3]])
    r = T.report(V, F)
    assert r["shells"] == 1, r["shells"]
    s = r["shell_detail"][0]
    assert s["bowtie_verts"] == 1, s
    assert s["genus_formula"] is None, s


def t_kind_is_scale_invariant():
    """判档只看「环围面积 / 壳面积」，与导出单位无关——缩放不许改档位。"""
    V, F = _tetra()
    a = T.report(V, F[:3])["shell_detail"][0]
    b = T.report(V * 0.01, F[:3])["shell_detail"][0]
    assert a["kind"] == b["kind"] == "OPEN", (a["kind"], b["kind"])
    assert abs(a["max_loop_frac"] - b["max_loop_frac"]) < 1e-9, (a, b)
    assert T.classify(0.0002) == "PINHOLE"
    assert T.classify(0.004) == "MIXED"
    assert T.classify(0.05) == "OPEN"


if __name__ == "__main__":
    tests = [t_closed_tetra, t_open_tetra_perimeter_is_3d,
             t_bowtie_vertex_kills_genus, t_kind_is_scale_invariant]
    bad = 0
    for t in tests:
        try:
            t()
            print("PASS %s" % t.__name__)
        except AssertionError as e:
            bad += 1
            print("FAIL %s: %s" % (t.__name__, e))
    print("test_uv_topology %d/%d PASS" % (len(tests) - bad, len(tests)))
    raise SystemExit(emit_rc(1 if bad else 0))
