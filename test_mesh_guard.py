# -*- coding: utf-8 -*-
"""mesh_guard / hand_geo_guard 纯函数单测（不需要 bpy）。

这两条判据是用来拦「把指头数做小、把皮肤做坏」的处置的，所以单测要覆盖：
  · 没动顶点时不该被打分（edges=0，PASS）
  · 单点拉开要能被检出，p95 判界是「≤1.30 才算过」
  · 自交命中即便 p95 很漂亮也必须 FAIL
  · 相邻顶点不算自交（否则每条边都会被数成自交）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mesh_guard as mg
import hand_geo_guard as gg


def _line():
    P = np.array([[0.0, 0, 0], [0.001, 0, 0], [0.002, 0, 0], [0.003, 0, 0]])
    E = np.array([[0, 1], [1, 2], [2, 3]])
    return P, E


def t_identity():
    P, E = _line()
    st = mg.ratio_stats(P, P, E, [])
    assert st["edges"] == 0 and st["p95"] == 1.0, st
    v = mg.verdict(st, 0)
    assert v["ok"] and v["verdict"] == "PASS", v


def t_moved_indices_eps():
    P, _E = _line()
    P1 = P.copy()
    P1[2, 0] += 0.00005
    assert mg.moved_indices(P, P1) == []
    P1[2, 0] += 0.0002
    assert mg.moved_indices(P, P1) == [2]


def t_stretch_detected():
    P, E = _line()
    P1 = P.copy()
    P1[3, 0] = 0.0060
    st = mg.ratio_stats(P, P1, E, [3])
    assert st["edges"] == 1, st
    assert st["max"] >= 2.9, st
    v = mg.verdict(st, 0)
    assert not v["ok"] and "p95" in " ".join(v["why"]), v


def t_p95_boundary_pass():
    v = mg.verdict({"edges": 10, "p95": 1.30}, 0)
    assert v["ok"], v


def t_self_intersect_blocks_even_if_clean():
    v = mg.verdict({"edges": 10, "p95": 1.00}, 3)
    assert not v["ok"] and v["verdict"] == "FAIL", v
    assert "自交" in v["why"][0], v


def t_near_nonadjacent_ignores_adjacent():
    P, _E = _line()
    E2 = np.array([[0, 1], [1, 2], [2, 3], [0, 2]])
    assert mg.near_nonadjacent(P, E2, [1]) == 0


def t_near_nonadjacent_detects_pinch():
    P = np.array([[0.0, 0, 0], [0.01, 0, 0], [0.01, 0.001, 0], [0.02, 0, 0]])
    E = np.array([[0, 1], [1, 3], [0, 3]])
    P1 = P.copy()
    P1[2] = np.array([0.001, 0.0, 0.0])
    assert mg.near_nonadjacent(P1, E, [2], tol=0.002) >= 1


def t_near_nonadjacent_tolerance():
    P = np.array([[0.0, 0, 0], [0.01, 0, 0], [0.01, 0.005, 0]])
    E = np.array([[0, 2], [1, 2]])
    assert mg.near_nonadjacent(P, E, [2], tol=0.002) == 0


def t_compare_wrapper():
    P, E = _line()
    res = gg.compare(P, P, E)
    assert res["verdict"] == "PASS" and res["moved"] == 0, res
    P1 = P.copy()
    P1[3, 0] = 0.0060
    res = gg.compare(P, P1, E)
    assert res["verdict"] == "FAIL" and res["moved"] == 1, res
    assert res["edge"]["p95"] > 1.30, res


def main():
    names = [k for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]
    fails = 0
    for n in names:
        try:
            globals()[n]()
            print("PASS " + n)
        except AssertionError as e:
            fails += 1
            print("FAIL " + n + " -> " + repr(e))
    print(str(len(names) - fails) + "/" + str(len(names)) + " PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
