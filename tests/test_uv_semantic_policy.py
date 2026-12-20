# -*- coding: utf-8 -*-
"""test_uv_semantic_policy.py — 自适应语义 UV 策略层最小钉桩（合成网格 / 策略分支）。"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tools.uv import uv_semantic_core as core
from tools.uv import uv_semantic_direction as sd
from tools.uv import uv_semantic_policy as sp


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
    V = np.array(V, float)
    F = np.array(F, dtype=object)
    # 简化 UV：无旋转的规则矩形，每个面角点 vt 与顶点同号
    VT = np.array([[(v[0] + 0.0) * 0.2, (1.0 - v[1]) * 0.2] for v in V], float)
    FT = [np.array(f, int) for f in F]
    return V, VT, F, FT


def _metrics(V, VT, F, FT, faces, D):
    m = core.chart_metrics_raw(V, VT, F, FT, faces, D)
    fs = core.flip_stats_obj(V, VT, F, FT, faces, zero_tol=1e-12, inclusive_zero=False)
    m['flips'] = fs['flips']
    m['flip_area_frac'] = fs['flip_area_frac']
    return m


def t_optimal_rigid_rotation_preserves_distortion_and_flips():
    V, VT, F, FT = _grid()
    faces = list(range(len(F)))
    # D 指向 3D -Y，规则 UV 中对应 +V
    D = {fi: np.array([0.0, -1.0, 0.0]) for fi in faces}
    # 先旋转 180° 模拟整体倒置
    VT2 = VT.copy()
    core.rotate_faces_uv(VT2, F, FT, faces, np.pi)
    b = _metrics(V, VT2, F, FT, faces, D)
    assert b['dir_cons'] < -0.95, b
    rot = sp.optimal_rigid_rotation(V, VT2, F, FT, faces, D)
    r = rot['metrics']
    assert abs(r['dir_cons'] - 1.0) < 0.02, r
    assert r['reverse_frac'] < 0.02, r
    # 刚性旋转：畸变与绕序完全守恒
    for k in ('dist_p50', 'dist_p95', 'dist_p99'):
        assert abs(r[k] - b[k]) < 1e-9, (k, b[k], r[k])
    assert r['flips'] == b['flips'] and abs(r['flip_area_frac'] - b['flip_area_frac']) < 1e-12
    # 只改本 chart 的 vt
    fs_vt = {int(t) for fi in faces for t in FT[fi]}
    assert set(int(x) for x in rot['changed_vt']) == fs_vt


def t_scheduler_keep_when_baseline_clean():
    V, VT, F, FT = _grid()
    faces = list(range(len(F)))
    D = {fi: np.array([0.0, -1.0, 0.0]) for fi in faces}
    plan = sp.schedule_chart_strategy(V, VT, F, FT, faces, D)
    assert plan['decision'] == 'keep' and plan['gate_pass'] is True, plan['decision']
    assert plan['selected']['kind'] == 'baseline'
    # 不应触发求解器：传入必爆的 solve_fn 验证未调用
    def _boom(*a, **k):
        raise AssertionError('baseline clean 时不应调用求解器')
    plan2 = sp.schedule_chart_strategy(V, VT, F, FT, faces, D, solve_fn=_boom)
    assert plan2['decision'] == 'keep'


def t_scheduler_rotation_priority_skips_solver_and_cut():
    V, VT, F, FT = _grid()
    faces = list(range(len(F)))
    D = {fi: np.array([0.0, -1.0, 0.0]) for fi in faces}
    VT2 = VT.copy()
    core.rotate_faces_uv(VT2, F, FT, faces, np.pi)
    def _boom(*a, **k):
        raise AssertionError('刚性旋转已足够时不应调用重展/剪裁')
    plan = sp.schedule_chart_strategy(V, VT2, F, FT, faces, D, solve_fn=_boom,
                                      cut_candidates=[{'name': 'bad_cut', 'vt': VT.copy(), 'changed_vt': []}])
    assert plan['decision'] == 'rotate' and plan['gate_pass'] is True, plan['decision']
    assert plan['selected']['kind'] == 'rotation'
    assert plan['selected']['angle_deg'] > 150


def t_scheduler_lscm_when_rotation_cannot_clean_pass():
    # 构造一个倒置 + 一个三角翻面的 chart：旋转虽能对齐方向但翻面仍在，需 LSCM 消除翻面
    V, VT, F, FT = _grid()
    faces = list(range(len(F)))
    # 人为把第一个面的两个 UV 角点交换，制造 1 个翻面（不改变其余面方向）
    VT2 = VT.copy()
    ft0 = list(FT[0])
    VT2[ft0[1]], VT2[ft0[2]] = VT2[ft0[2]].copy(), VT2[ft0[1]].copy()
    # 同时整图旋转，让方向倒置
    core.rotate_faces_uv(VT2, F, FT, faces, np.pi)
    D = {fi: np.array([0.0, 1.0, 0.0]) for fi in faces}  # 指向 +Y（与规则 UV +V 相反）
    # 将 D 反成能让规则矩形正向对齐：D=-Y 才会映射到 +V；规则 VT 的 v 随 3D y 减小而增大
    D = {fi: np.array([0.0, -1.0, 0.0]) for fi in faces}
    b = _metrics(V, VT2, F, FT, faces, D)
    old = sp._EVALUATE_BASE_THRESHOLD if hasattr(sp, '_EVALUATE_BASE_THRESHOLD') else None
    # 放宽 quality 门槛，只检验调度分支：rotation 有 flip 不能 clean pass；solver 返回干净候选
    policy = dict(sp.DEFAULT_POLICY)
    policy.update(quality_dir=0.2, quality_rev=0.8, flip_gate=True)
    called = {'solve': 0}
    def fake_solve(V_, VT_, F_, FT_, faces_, D_, s_, **kw):
        called['solve'] += 1
        # 返回原始规则 UV（无翻面、方向正确）
        out = VT.copy()
        class R(dict):
            pass
        r = R(ok=True, ok_gate=True, lam=kw.get('lam', 0.02), metrics=_metrics(V, out, F, FT, faces, D))
        r['metrics']['dir_cons'] = 0.99
        r['metrics']['reverse_frac'] = 0.0
        r['metrics']['flips'] = 0
        r['metrics']['flip_area_frac'] = 0.0
        r['vt'] = out
        r['changed_vt'] = []
        r['kind'] = 'lscm'
        return r
    # 传入 solve_candidates 时由 schedule 直接评估候选；fake_solve 通过 solve_fn 产生候选
    plan = sp.schedule_chart_strategy(V, VT2, F, FT, faces, D, policy=policy, s={}, solve_fn=fake_solve,
                                      solve_lambdas=(0.02,), cut_candidates=[])
    assert called['solve'] == 1, called
    assert plan['decision'] in ('lscm', 'solve'), plan['decision']
    assert plan['gate_pass'] is True


def t_radial_center_and_alignment_on_synthetic_fan():
    # 3D 平面网格 x∈[0,1]（径向）, y∈[0,2]（角向）；UV 映射为极坐标扇环
    nr, nt = 4, 5
    V = []
    for i in range(nr):
        for j in range(nt):
            V.append([i / (nr - 1), j / (nt - 1), 0.0])
    F = []
    for i in range(nr - 1):
        for j in range(nt - 1):
            a = i * nt + j; b = (i + 1) * nt + j
            c = (i + 1) * nt + j + 1; d = i * nt + j + 1
            F.append([a, b, c, d])
    V = np.array(V, float); F = np.array(F, dtype=object)
    VT = []
    for i in range(nr):
        r = 1.0 + 0.4 * i / (nr - 1)
        for j in range(nt):
            th = 0.5 * j / (nt - 1)
            VT.append([r * np.cos(th), r * np.sin(th)])
    VT = np.array(VT, float)
    FT = [np.array(f, int) for f in F]
    faces = list(range(len(F)))
    # 3D D 沿 +x（3D 径向）→ UV 中应为径向
    D = {fi: np.array([1.0, 0.0, 0.0]) for fi in faces}
    c = sd.fit_uv_radial_center(VT, F, FT, faces)
    assert abs(c[0]) < 1e-6 and abs(c[1]) < 1e-6, c
    rad = sd.evaluate_radial_alignment(V, VT, F, FT, faces, D, center=c)
    assert rad['dir_cons'] > 0.99, rad
    assert rad['reverse_frac'] < 0.01, rad
    par = _metrics(V, VT, F, FT, faces, D)
    assert rad['dir_cons'] > par['dir_cons'] + 0.2, (rad, par['dir_cons'])


def t_solve_target_uv_dirs_parallel_and_u_target():
    V, VT, F, FT = _grid()
    faces = [0]
    s, D, sf, comps, seeds = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    # 默认 +V 目标
    res_v = sd.solve_dir_lscm(V, F, faces, D, s, lam=1.0, corner_nodes=FT)
    vt_v = VT.copy()
    for nd, uv in res_v['uv'].items():
        vt_v[nd] = uv
    m_v = _metrics(V, vt_v, F, FT, faces, D)
    assert m_v['dir_cons'] > 0.9, m_v
    # 目标 +U（target_uv_dirs=(1,0)）
    res_u = sd.solve_dir_lscm(V, F, faces, D, s, lam=1.0, corner_nodes=FT,
                              target_uv_dirs={0: (1.0, 0.0)})
    vt_u = VT.copy()
    for nd, uv in res_u['uv'].items():
        vt_u[nd] = uv
    f = F[0]; ft = FT[0]; p = [V[int(v)] for v in f]; uv = vt_u[[int(t) for t in ft]]
    jsum = np.zeros(2)
    for k in range(1, len(f) - 1):
        jd, ar, _ = core.face_uv_dir(p[0], p[k], p[k+1], uv[0], uv[k], uv[k+1], D[0])
        jsum += ar * jd
    jn = jsum / np.linalg.norm(jsum)
    assert jn[0] > 0.9 and abs(jn[1]) < 0.1, jn


def t_pareto_front_excludes_dominated():
    cands = [
        dict(name='base', metrics=dict(dir_cons=0.4, reverse_frac=0.5, dist_p95=1.2, dist_p99=1.5, flips=0)),
        dict(name='rot', metrics=dict(dir_cons=0.8, reverse_frac=0.05, dist_p95=1.2, dist_p99=1.5, flips=0)),
        dict(name='bad', metrics=dict(dir_cons=0.7, reverse_frac=0.2, dist_p95=1.8, dist_p99=2.2, flips=0)),
        dict(name='lscm', metrics=dict(dir_cons=0.9, reverse_frac=0.01, dist_p95=1.5, dist_p99=2.0, flips=0)),
    ]
    front = sp.pareto_front(cands)
    names = {c['name'] for c in front}
    assert 'base' not in names and 'bad' not in names, names
    assert 'rot' in names and 'lscm' in names, names


def t_distortion_guard_handles_zero_uv_area_without_crashing():
    # 零 UV 面积 chart 的 dist_p95/p99 为 None：护栏应判不通过，而不是 TypeError 崩掉调度
    base = dict(dist_p95=None, dist_p99=None, flip_area_frac=0.0, flips=0, dir_cons=0.0, reverse_frac=1.0)
    cand = dict(dist_p95=None, dist_p99=None, flip_area_frac=0.0, flips=0, dir_cons=0.0, reverse_frac=1.0)
    g = sp.distortion_guard(cand, base)
    assert g == dict(p95_ok=False, p99_ok=False, flip_ok=True, ok=False), g
    V = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]], float)
    F = np.array([[0, 1, 2]], dtype=object); FT = F.copy()
    plan = sp.schedule_chart_strategy(V, np.zeros((3, 2)), F, FT, [0], {0: np.array([0., -1., 0.])})
    assert plan['decision'] == 'keep' and plan['gate_pass'] is False, plan['decision']


def t_default_solve_options_and_metrics():
    V, VT, F, FT = _grid()
    faces = [0]
    s, D, _sf, _comps, _seeds = sd.build_growth_field(V, F, faces, axis=1, top_frac=0.2)
    req = sp._SolveRequest(V, VT, F, FT, faces, D, FT)
    a = sp._default_solve(req, s, 1.0)
    assert a['kind'] == 'lscm' and a['metrics']['flips'] == 0 and a['metrics']['dir_cons'] > 0.9, a
    b = sp._default_solve(req, s, 1.0, target_uv_dirs={0: (1.0, 0.0)})
    assert b['kind'] == 'lscm' and b['metrics']['flips'] == 0, b



def t_normalize_policy_params_and_call_modes_equivalence():
    V, VT, F, FT = _grid()
    faces = list(range(len(F)))
    D = {fi: np.array([0.0, -1.0, 0.0]) for fi in faces}
    eb = sp.normalize_evaluate_solution_params()
    assert eb["corner_nodes"] is None and eb["direction_mode"] == "parallel" and eb["radial_center"] is None
    s0, D0, _sf, _c, _se = sd.build_growth_field(V, F, [0], axis=1, top_frac=0.2)
    res = sd.solve_dir_lscm(V, F, [0], D0, s0, lam=1.0, corner_nodes=FT)
    ekw = dict(corner_nodes=FT, direction_mode='radial', radial_center=(0.2, 0.2))
    ea = sp.evaluate_solution(V, VT, F, FT, [0], D0, res, **ekw)
    ebp = sp.evaluate_solution(V, VT, F, FT, [0], D0, res, params=ekw)
    assert ea == ebp
    sb = sp.normalize_schedule_chart_strategy_params()
    assert sb["s"] is None and sb["policy"] is None and sb["structure"] is None
    assert sb["solve_fn"] is None and sb["solve_lambdas"] is None and sb["cut_candidates"] is None
    skw = dict(s=None, policy=dict(dict(sp.DEFAULT_POLICY), quality_dir=0.5), structure=None,
               radial_center=None, solve_fn=None, solve_lambdas=None, corner_nodes=FT,
               solver_kwargs=None, cut_candidates=[])
    pa = sp.schedule_chart_strategy(V, VT, F, FT, faces, D, **skw)
    pp = sp.schedule_chart_strategy(V, VT, F, FT, faces, D, params=skw)
    assert pa == pp
    assert pa["decision"] == "keep" and pa["gate_pass"] is True
    for fn in (sp.normalize_evaluate_solution_params, sp.normalize_schedule_chart_strategy_params):
        try:
            fn({"not_a_param": 1})
            assert False, "unknown mapping key must fail"
        except ValueError:
            pass
        try:
            fn(not_a_param=1)
            assert False, "unknown keyword must fail"
        except TypeError:
            pass
    for call in (lambda: sp.evaluate_solution(V, VT, F, FT, [0], D0, res, *ekw.values()),
                 lambda: sp.evaluate_solution(V, VT, F, FT, [0], D0, res, FT, corner_nodes=FT),
                 lambda: sp.evaluate_solution(V, VT, F, FT, [0], D0, res, FT, params={"corner_nodes": FT}),
                 lambda: sp.schedule_chart_strategy(V, VT, F, FT, faces, D, *skw.values()),
                 lambda: sp.schedule_chart_strategy(V, VT, F, FT, faces, D, None, s=None),
                 lambda: sp.schedule_chart_strategy(V, VT, F, FT, faces, D, None, params={"s": None})):
        try:
            call()
            assert False, "duplicate positional/keyword/params must fail"
        except TypeError:
            pass
    try:
        sp.evaluate_solution(V, VT, F, FT, [0], D0, res, 1, 2, 3, 4)
        assert False, "too many evaluate_solution positional config args must fail"
    except TypeError:
        pass
    try:
        sp.schedule_chart_strategy(V, VT, F, FT, faces, D, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
        assert False, "too many schedule positional config args must fail"
    except TypeError:
        pass
    print("OK normalize_policy_params_and_call_modes_equivalence")

def main():
    fns = (t_optimal_rigid_rotation_preserves_distortion_and_flips,
           t_scheduler_keep_when_baseline_clean,
           t_scheduler_rotation_priority_skips_solver_and_cut,
           t_scheduler_lscm_when_rotation_cannot_clean_pass,
           t_radial_center_and_alignment_on_synthetic_fan,
           t_solve_target_uv_dirs_parallel_and_u_target,
           t_pareto_front_excludes_dominated,
           t_distortion_guard_handles_zero_uv_area_without_crashing,
           t_default_solve_options_and_metrics,
           t_normalize_policy_params_and_call_modes_equivalence)
    for fn in fns:
        fn()
        print('PASS', fn.__name__)
    print('%d/%d PASS' % (len(fns), len(fns)))


if __name__ == '__main__':
    main()
