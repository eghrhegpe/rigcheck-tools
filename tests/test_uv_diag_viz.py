# -*- coding: utf-8 -*-
"""uv_diag_viz 冷门诊断模块回归：密度口径、岛明度、三联图分栏与确定性渲染。"""
from __future__ import annotations
import hashlib

import numpy as np
from PIL import Image

from tools.uv import uv_diag_viz as DV


class _G:
    def __init__(self, V, F):
        self.vertices = np.asarray(V, float)
        self.faces = np.asarray(F, int)


def _fixture():
    V = []
    F = []
    for ox in (0.0, 0.2):
        b = len(V)
        V += [[ox, 0, 0], [ox + 0.1, 0, 0], [ox + 0.1, 0.1, 0], [ox, 0.1, 0]]
        F += [[b, b + 1, b + 2], [b, b + 2, b + 3]]
    uv = np.array([[0.05, 0.05], [0.45, 0.05], [0.45, 0.45], [0.05, 0.45],
                   [0.55, 0.55], [0.95, 0.55], [0.95, 0.95], [0.55, 0.95]], float)
    tex = Image.fromarray(np.dstack([np.tile(np.arange(64, dtype=np.uint8), (64, 1))] * 3), "RGB")
    return _G(V, F), uv, tex


def test_island_density_reports_labels_and_density():
    g, uv, _ = _fixture()
    dens_face, a3, stat = DV._island_density(g, uv, 256)
    assert len(dens_face) == len(g.faces) and len(a3) == len(g.faces)
    assert stat["islands"] == 2 and stat["_n"] == 2
    assert stat["_lab"].shape == (len(g.faces),)
    assert stat["p5"] <= stat["p50"] <= stat["p95"]
    # 两个等面积方形岛：三角 3D 面积 = 0.5*0.1*0.1 = 0.005，UV 面积 = 0.5*0.4*0.4 = 0.08
    assert np.allclose(dens_face, 256 * np.sqrt(0.08 / 0.005), rtol=1e-6)


def test_island_brightness_monotonic_and_bounded():
    lab_f = np.array([0, 0, 1, 1, 2, 2])
    a3 = np.array([1.0, 1.0, 3.0, 3.0, 6.0, 6.0])
    k = DV._island_brightness(lab_f, a3, 3)
    assert np.all(k >= 0.55) and np.all(k <= 1.0)
    assert k[0] < k[2] < k[4]


def test_three_panels_and_inset_are_layered_without_mutating_uv():
    g, uv, img = _fixture()
    dens_face, a3, stat = DV._island_density(g, uv, 64)
    F = np.asarray(g.faces, int)
    UV = uv.copy()
    geom = DV._GeomBundle(F, UV, a3, stat["_lab"], stat["islands"])
    A = DV._panel_wireframe(img, 64, geom)
    B = DV._panel_density(geom, dens_face)
    C = DV._panel_occupancy(geom)
    assert A.size == B.size == C.size == (DV.S, DV.S)
    assert np.array_equal(UV, uv)
    ca = np.asarray(C)
    assert np.any(np.all(ca[..., :3] == (60, 170, 90), axis=-1))
    before = np.asarray(A).copy()
    DV._add_worst_island_inset(A, img, geom, dens_face, 1440.0)
    assert not np.array_equal(before, np.asarray(A))


def test_render_is_deterministic_and_keeps_three_column_layout():
    g, uv, img = _fixture()
    old = DV._load
    try:
        DV._load = lambda glb: (g, uv, img, 64, 0.02)
        a = DV.render("dummy.glb", preset="full_1440", title="t")
        b = DV.render("dummy.glb", preset="full_1440", title="t")
    finally:
        DV._load = old
    assert a.size == b.size and a.size[1] > DV.HDR + DV.S
    assert hashlib.sha256(a.tobytes()).digest() == hashlib.sha256(b.tobytes()).digest()
    px = a.load()
    assert px[5, 5] == (14, 14, 14)
