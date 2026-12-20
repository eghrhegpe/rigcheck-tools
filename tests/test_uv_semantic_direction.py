# -*- coding: utf-8 -*-
"""test_uv_semantic_direction.py — 通用方向场 + 方向约束 LSCM 最小钉桩（合成平面网格）。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_semantic_core as core
from tools.uv import uv_semantic_direction as sd


def _grid(nr=3, nc=3):
    V = []
    for r in range(nr):
        for c in range(nc):
            V.append([0.5 * c, 1.0 - 0.5 * r, 0.0])
    F = []
    for r in range(nr - 1):
        for c in range(nc - 1):
            a = r * nc + c
            b = r * nc + c + 1
            d = (r + 1) * nc + c
            e = (r + 1) * nc + c + 1
            F.append([a, b, e, d])
    return np.array(V, float), np.array(F, dtype=object)


def t_growth_field_default_top_seeds_point_down():
    V, F = _grid()
    faces = list(range(len(F)))
    s, D, sf, comps, seeds = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    assert len(comps) == 1, len(comps)
    assert seeds == {0, 1, 2}, seeds
    assert np.isfinite(s).all() and s.min() == 0.0 and s.max() > 0.9
    for fi in faces:
        assert D[fi] @ np.array([0., -1., 0.]) > 0.9, (fi, D[fi])
    assert 0.2 < sf[0] < 0.3, sf[0]


def t_growth_field_explicit_roots_flip_direction_and_validate():
    V, F = _grid()
    faces = list(range(len(F)))
    roots = {6, 7, 8}  # bottom row
    s, D, sf, comps, seeds = sd.build_growth_field(V, F, faces, root_vertex_ids=roots)
    assert seeds == roots
    for fi in faces:
        assert D[fi] @ np.array([0., 1., 0.]) > 0.9, (fi, D[fi])
    bad = False
    try:
        sd.build_growth_field(V, F, faces, root_vertex_ids={0, 99})
    except ValueError:
        bad = True
    assert bad, "域外 root_vertex_ids 应抛 ValueError"


def t_solve_dir_lscm_aligns_uv_and_is_finite():
    V, F = _grid()
    faces = list(range(len(F)))
    s, D, sf, comps, seeds = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    res = sd.solve_dir_lscm(V, F, faces, D, s, lam=1.0, g_target=0.72)
    assert res is not None and len(res['uv']) == len(V)
    uv = res['uv']
    assert all(np.all(np.isfinite(uv[v])) for v in range(len(V)))
    # 用与共享 chart_metrics 相同口径评估方向和畸变
    VT = np.array([uv[v] for v in range(len(V))], float)
    r = core.chart_metrics(V, VT, F, F, faces, D)
    assert r['dir_cons'] > 0.9, r
    assert r['reverse_frac'] < 0.05, r
    assert r['dist_p95'] < 2.0, r
    fs = core.flip_stats_map(V, F, faces, uv)
    assert fs['flips'] == 0, fs



def t_solve_radial_lscm_synthetic_fan():
    # 3D 平面 x∈[0,1]（径向）、y∈[0,1]（角向），UV 为极坐标扇环；D 沿 3D +x。
    nr, nt = 4, 4
    V = np.array([[i / (nr - 1), j / (nt - 1), 0.0] for i in range(nr) for j in range(nt)], float)
    F = []
    for i in range(nr - 1):
        for j in range(nt - 1):
            F.append([i * nt + j, (i + 1) * nt + j, (i + 1) * nt + j + 1, i * nt + j + 1])
    F = np.array(F, dtype=object)
    VT = []
    for i in range(nr):
        r = 1.0 + 0.3 * i / (nr - 1)
        for j in range(nt):
            th = 0.4 * j / (nt - 1)
            VT.append([r * np.cos(th), r * np.sin(th)])
    VT = np.array(VT, float)
    FT = [np.array(f, int) for f in F]
    faces = list(range(len(F)))
    D = {fi: np.array([1.0, 0.0, 0.0]) for fi in faces}
    s = np.zeros(len(V))
    for i in range(nr):
        for j in range(nt):
            s[i * nt + j] = i / (nr - 1)
    c = sd.fit_uv_radial_center(VT, F, FT, faces)
    res = sd.solve_radial_lscm(V, F, FT, faces, D, s, VT, center=c, iters=2,
                               lam=0.5, corner_nodes=FT)
    assert res is not None and 'center' in res and res['iters'] == 2
    vt = VT.copy()
    for nd, uv in res['uv'].items():
        vt[int(nd)] = uv
    rad = sd.evaluate_radial_alignment(V, vt, F, FT, faces, D, center=res['center'])
    assert rad['dir_cons'] > 0.85, rad
    fs = core.flip_stats_map(V, F, faces, res['uv'], zero_tol=0.0, inclusive_zero=True)
    assert fs['flips'] == 0, fs

def t_solve_dir_lscm_options_and_call_modes():
    base = sd.normalize_dir_lscm_params()
    assert (base['lam'], base['g_target'], base['pin_weight'], base['target_v_scale']) == (1.0, 0.72, 50.0, 0.6)
    assert base['corner_nodes'] is None and base['target_uv_dirs'] is None and base['pin_uv_dir'] is None
    cfg = sd.normalize_dir_lscm_params({'lam': .3}, g_target=.6, pin_weight=20., target_v_scale=.8)
    assert (cfg['lam'], cfg['g_target'], cfg['pin_weight'], cfg['target_v_scale']) == (.3, .6, 20., .8)
    got = False
    try:
        sd.normalize_dir_lscm_params({'not_a_param': 1})
    except ValueError:
        got = True
    assert got
    got = False
    try:
        sd.normalize_dir_lscm_params(not_a_param=1)
    except TypeError:
        got = True
    assert got
    V, F = _grid()
    faces = list(range(len(F)))
    s, D, sf, comps, seeds = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    opts = dict(lam=.3, g_target=.6, pin_weight=20., target_v_scale=.8)
    r_kw = sd.solve_dir_lscm(V, F, faces, D, s, **opts)
    r_params = sd.solve_dir_lscm(V, F, faces, D, s, params=opts)
    def same(a, b):
        assert list(a) == list(b)
        for k in ('vid', 'vertex_of_node', 'root', 'tip', 'slen', 'lam', 'g_target'):
            assert a[k] == b[k], (k, a[k], b[k])
        assert list(a['uv']) == list(b['uv'])
        for k in a['uv']:
            np.testing.assert_array_equal(a['uv'][k], b['uv'][k])
    same(r_params, r_kw)
    for call in (lambda: sd.solve_dir_lscm(V, F, faces, D, s, .3),
                 lambda: sd.solve_dir_lscm(V, F, faces, D, s, .3, lam=.3),
                 lambda: sd.solve_dir_lscm(V, F, faces, D, s, .3, params={'lam': .3}),
                 lambda: sd.solve_dir_lscm(V, F, faces, D, s, *opts.values())):
        got = False
        try:
            call()
        except TypeError:
            got = True
        assert got


def t_growth_field_options_and_call_modes():
    base = sd.normalize_growth_field_params()
    assert (base["root_vertex_ids"], base["axis"], base["top_frac"], base["fallback_dir"]) == (None, 1, 0.015, None)
    assert sd.normalize_growth_field_params({"axis": 0, "top_frac": 0.1}).get("axis") == 0
    for bad in (lambda: sd.normalize_growth_field_params({"nope": 1}),
                lambda: sd.normalize_growth_field_params(nope=1)):
        got = False
        try:
            bad()
        except (ValueError, TypeError):
            got = True
        assert got
    V, F = _grid()
    faces = list(range(len(F)))
    opts = {"root_vertex_ids": None, "axis": 1, "top_frac": 0.2, "fallback_dir": None}
    ref = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    calls = (
        lambda: sd.build_growth_field(V, F, faces, **opts),
        lambda: sd.build_growth_field(V, F, faces, params=opts),
    )
    for call in calls:
        got = call()
        np.testing.assert_array_equal(got[0], ref[0])
        assert got[2] == ref[2] and sorted(got[3]) == sorted(ref[3]) and got[4] == ref[4]
        for fi in faces:
            np.testing.assert_array_equal(got[1][fi], ref[1][fi])
    for call in (lambda: sd.build_growth_field(V, F, faces, None),
                 lambda: sd.build_growth_field(V, F, faces, None, 1, axis=1),
                 lambda: sd.build_growth_field(V, F, faces, *opts.values()),
                 lambda: sd.build_growth_field(V, F, faces, None, params={"root_vertex_ids": None})):
        got = False
        try:
            call()
        except TypeError:
            got = True
        assert got


def main():
    fns = (t_growth_field_default_top_seeds_point_down,
           t_growth_field_explicit_roots_flip_direction_and_validate,
           t_solve_dir_lscm_aligns_uv_and_is_finite,
           t_projected_direction_field_basic,
           t_solve_dir_lscm_corner_nodes_split_seam,
           t_solve_dir_lscm_default_path_unchanged,
           t_solve_radial_lscm_synthetic_fan,
           t_solve_dir_lscm_options_and_call_modes,
           t_growth_field_options_and_call_modes)
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print("%d/%d PASS" % (len(fns), len(fns)))


def t_projected_direction_field_basic():
    V, F = _grid()
    faces = list(range(len(F)))
    D = sd.build_projected_direction_field(V, F, faces, (0.0, -2.0, 0.0))
    for fi in faces:
        assert abs(np.linalg.norm(D[fi]) - 1.0) < 1e-9
        assert D[fi] @ np.array([0., -1., 0.]) > 0.999, (fi, D[fi])
    # 与面法向平行的方向回退为单位输入方向
    V2 = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]], float)
    F2 = np.array([[0, 1, 2]], dtype=object)
    D2 = sd.build_projected_direction_field(V2, F2, [0], (0., 0., 1.))
    assert np.allclose(D2[0], [0., 0., 1.]), D2
    bad = False
    try:
        sd.build_projected_direction_field(V, F, faces, (0., 0., 0.))
    except ValueError:
        bad = True
    assert bad


def t_solve_dir_lscm_corner_nodes_split_seam():
    # 两个 quad 共用中间一列的 3D 顶点，但 UV 角点编号在接缝两侧分开，
    # 模拟腿/袖筒被切开后的 UV 拓扑；corner_nodes 必须让缝两侧得到独立 UV。
    V, F = _grid(3, 3)
    faces = [0, 1]  # 左列 + 右列两个 quad
    s, D, sf, comps, seeds = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    # 每个 quad 独立 4 个 UV 角点：face0 -> vt 0..3, face1 -> vt 4..7
    FT = {0: [0, 1, 2, 3], 1: [4, 5, 6, 7]}
    face0 = list(F[0])
    face1 = list(F[1])
    assert set(face0) & set(face1), "两 quad 应共享 3D 边"
    res = sd.solve_dir_lscm(V, F, faces, D, s, lam=0.2, corner_nodes=FT)
    assert res is not None and len(res['uv']) == 8, res['vid']
    # 接缝处同 3D 顶点的两个 UV 节点应各自存在且通常不同
    shared = [v for v in face0 if v in face1]
    for v in shared:
        t0 = FT[0][face0.index(v)]
        t1 = FT[1][face1.index(v)]
        assert t0 in res['uv'] and t1 in res['uv']
        assert not np.allclose(res['uv'][t0], res['uv'][t1]), (v, t0, t1)
        assert res['vertex_of_node'][t0] == v and res['vertex_of_node'][t1] == v


def t_solve_dir_lscm_default_path_unchanged():
    # 默认路径（corner_nodes=None）与旧签名同样返回顶点键 uv；额外键仅增不删
    V, F = _grid()
    faces = list(range(len(F)))
    s, D, sf, comps, seeds = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    res = sd.solve_dir_lscm(V, F, faces, D, s, lam=1.0)
    assert set(res['uv']) == set(range(len(V)))
    assert res['vertex_of_node'][3] == 3


if __name__ == "__main__":
    main()
    raise SystemExit(0)
