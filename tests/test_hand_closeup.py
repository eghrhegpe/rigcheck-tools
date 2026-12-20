# -*- coding: utf-8 -*-
"""hand_closeup 纯函数单测：点云变换、主轴判定与单侧手中心。"""
import os
import sys
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_closeup as hc  # noqa: E402


def t_world_verts_applies_world_matrix():
    ob = SimpleNamespace(
        matrix_world=np.array([[1, 0, 0, 2], [0, 1, 0, 3], [0, 0, 1, 4], [0, 0, 0, 1]], float),
        data=SimpleNamespace(vertices=[SimpleNamespace(co=np.array([1.0, 0.0, 0.0])),
                                       SimpleNamespace(co=np.array([0.0, 1.0, 0.0]))]),
    )
    W = hc.world_verts([ob])
    assert np.allclose(W, [[3, 3, 4], [2, 4, 4]])


def t_axes_of_picks_height_arm_depth_by_span():
    xs = np.linspace(-0.5, 0.5, 11)
    ys = np.linspace(-0.125, 0.125, 5)
    zs = np.linspace(0.0, 2.0, 11)
    W = np.array([[x, y, z] for x in xs for y in ys for z in zs], float)
    lo, hi, spans, up, arm, depth = hc.axes_of(W)
    assert (up, arm, depth) == (2, 0, 1), (spans, up, arm, depth)
    assert spans[2] > spans[0] > spans[1]
    assert np.all(hi > lo)


def t_hand_center_uses_tip_band_and_inward_shift():
    zs = np.linspace(0.0, 2.0, 201)
    body = np.array([[0.0, 0.0, z] for z in zs])
    tip = np.array([[1.0, 0.0, z] for z in zs if 1.32 <= z <= 1.68])
    W = np.vstack([body, tip])
    lo, hi, spans, up, arm, depth = hc.axes_of(W)
    c = hc.hand_center(W, hi, spans, up, arm, depth, sign=1, inward_frac=0.10)
    assert abs(c[0] - 0.90) < 1e-9, "沿手臂轴往掌侧退 0.10"
    assert 1.40 < c[2] < 1.60, c


def t_parse_options_defaults_and_missing_src():
    assert hc._parse_options({}) is None
    p = hc._parse_options({"src": "a/b.obj", "outdir": "/tmp/out", "res": "512",
                           "side": "L", "ortho": "0.1", "json": "j.json"})
    assert p == {"src": "a/b.obj", "outdir": "/tmp/out", "tag": "b", "res": 512,
                 "side": "L", "ortho_k": 0.1, "json": "j.json"}
    q = hc._parse_options({"src": "a/b.obj"}, base_dir="/tmp")
    assert q["outdir"] == "/tmp" and q["side"] == "both" and q["res"] == 1200


def t_side_signs_maps_lr_and_both():
    assert hc.side_signs("both") == {"L": 1, "R": -1}
    assert hc.side_signs("L") == {"L": 1}
    assert hc.side_signs("R") == {"R": -1}

from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))