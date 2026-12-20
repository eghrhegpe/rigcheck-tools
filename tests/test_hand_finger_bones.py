# -*- coding: utf-8 -*-
"""hand_finger_bones 纯函数单测：折线取点与骨段划分（不需要 bpy）。"""
import os, sys
import numpy as np
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from hand import hand_finger_bones as hb


def t_endpoints():
    p = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    assert np.allclose(hb.path_point(p, 0.0), [0, 0, 0])
    assert np.allclose(hb.path_point(p, 1.0), [2, 0, 0])


def t_midpoint():
    p = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    assert np.allclose(hb.path_point(p, 0.5), [1, 0, 0])
    assert np.allclose(hb.path_point(p, 0.25), [0.5, 0, 0])


def t_segments_cover_tip_to_base():
    """三段必须从指尖(0)接到基座(1)，且顺序为 03→02→01（远端先）。"""
    segs = hb.SEGS
    assert segs[0][0] == "01" and abs(segs[0][1] - 1.0) < 1e-9
    assert abs(segs[-1][2]) < 1e-9
    for a, b in zip(segs, segs[1:]):
        assert abs(a[2] - b[1]) < 1e-9, (a, b)


def t_short_path_no_crash():
    p = np.array([[0, 0, 0]], float)
    assert np.allclose(hb.path_point(p, 0.7), [0, 0, 0])


def t_path_point_clamps_out_of_range():
    p = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    assert np.allclose(hb.path_point(p, -0.5), [0, 0, 0])
    assert np.allclose(hb.path_point(p, 1.5), [2, 0, 0])


def t_parse_options_injected_argv():
    o = hb._parse_options(["--side", "l", "--merge=.02", "--json", "o.json"])
    assert o == {"side": "L", "merge": 0.02, "save": None, "json": "o.json"}
    o2 = hb._parse_options(["--save=out.blend", "--side=R"])
    assert o2 == {"side": "R", "merge": 0.010, "save": "out.blend", "json": None}
    assert hb._parse_options([]) == {"side": "R", "merge": 0.010, "save": None, "json": None}


def t_tube_path_returns_ring_centroids():
    xs = np.linspace(0.0, 1.0, 101)
    V = np.stack([xs, np.zeros_like(xs), np.zeros_like(xs)], axis=1)
    path = hb.tube_path(V, xs, np.arange(101), 1.0)
    assert path.shape == (11, 3)
    assert np.allclose(path[:, 0], np.arange(0.0, 1.01, 0.1), atol=1e-9)


def t_weights_for_f_band_contract():
    assert np.allclose(hb.weights_for_f(0.0), (0.0, 0.0, 1.0, 0.0))
    assert np.allclose(hb.weights_for_f(0.39), (0.0, 0.0, 1.0, 0.0))
    assert np.allclose(hb.weights_for_f(0.40), (0.0, 1.0, 0.0, 0.0))
    assert np.allclose(hb.weights_for_f(0.55), (0.0, 0.5, 0.5, 0.0))
    assert np.allclose(hb.weights_for_f(0.70), (1.0, 0.0, 0.0, 0.0))
    assert np.allclose(hb.weights_for_f(0.82), (0.52, 0.48, 0.0, 0.0))
    assert np.allclose(hb.weights_for_f(0.95), (0.5, 0.0, 0.0, 0.25))
    assert np.allclose(hb.weights_for_f(1.0), (0.0, 0.0, 0.0, 0.5))


def t_bone_segments_follow_segs():
    p = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    segs = hb.bone_segments(p)
    assert [s[0] for s in segs] == ["01", "02", "03"]
    for (suf, p0, p1), (_, f0, f1) in zip(segs, hb.SEGS):
        assert np.allclose(p0, hb.path_point(p, f0))
        assert np.allclose(p1, hb.path_point(p, f1))


def t_rank_tube_names_projects_base_on_width_and_marks_thumb():
    def tube(k, base_x, length):
        return {"k": k, "L": length, "path": np.array([[0, 0, 0], [base_x, 0, 0]], float)}

    tubes = [tube(0, 2.0, 0.40), tube(1, 0.0, 1.0), tube(2, 1.0, 1.0)]
    names, proj, ranked = hb.rank_tube_names(tubes, np.array([1.0, 0.0, 0.0]))
    assert np.allclose(proj, [2.0, 0.0, 1.0])
    assert names == ["DEF-thumb", "DEF-f1", "DEF-f2"], "names 必须按 tubes 下标对齐"
    assert [int(t["k"]) for _idx, _nm, t in ranked] == [1, 2, 0]


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
