# -*- coding: utf-8 -*-
"""uv_semantic_policy.py — 语义 UV 自适应策略层：保留 → 刚性旋转 → 径向/平行方向求解 → 剪裁候选。

第三层共享抽象（位于几何/方向场与方向约束 LSCM 之上）：
  - `optimal_rigid_rotation`：零畸变代价的刚体最优方向对齐（旋转不改变岛内畸变/绕序）；
  - `chart_quality_pass`：语义质量门（方向一致性/反转率/绕序翻面）；
  - `pareto_front`：候选非支配筛选（方向↑、反转↓、畸变↓、翻面↓）；
  - `schedule_chart_strategy`：按 L0 保留 → L1 旋转 → L2/L3 方向 LSCM → L4 剪裁候选逐级尝试，
    能旋转解决的不重展，能自然参数化（radial）解决的不剪裁，无收益时回退；
  - `evaluate_uv` / `evaluate_solution`：统一候选评估（与 uv_semantic_core 同口径）。
"""
import os as _os
import sys as _sys

import numpy as np

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
try:
    from . import uv_semantic_core as core
    from . import uv_semantic_direction as sd
except ImportError:  # 直接脚本/smoke 导入
    import uv_semantic_core as core
    import uv_semantic_direction as sd

DEFAULT_POLICY = dict(
    quality_dir=0.65,
    quality_rev=0.15,
    flip_gate=True,
    p95_factor=1.15,
    p95_floor=2.0,
    p99_factor=1.05,
    p99_floor=4.0,
    flip_area_slack=0.0005,
    flip_area_floor=0.001,
    min_dir_gain=0.10,
    min_rev_drop=0.08,
    fallback_dir_gain=0.05,
    score_p95_weight=0.15,
    lambdas=(1.0, 0.2, 0.05, 0.02),
)


def evaluate_uv(V, VT, F, FT, faces, D_map, direction_mode='parallel', radial_center=None):
    """统一候选评估；返回 chart_metrics_raw + 正式翻面读数（zero_tol=1e-12）。"""
    faces = sorted(int(x) for x in faces)
    m = core.chart_metrics_raw(V, VT, F, FT, faces, D_map)
    fs = core.flip_stats_obj(V, VT, F, FT, faces, zero_tol=1e-12, inclusive_zero=False)
    out = dict(faces=len(faces), area3=float(m['area3']), uvarea=float(m['uvarea']),
               dist_p50=float(m['dist_p50']) if m['dist_p50'] is not None else None,
               dist_p95=float(m['dist_p95']) if m['dist_p95'] is not None else None,
               dist_p99=float(m['dist_p99']) if m['dist_p99'] is not None else None,
               dir_cons=float(m['dir_cons']), reverse_frac=float(m['reverse_frac']),
               flips=int(fs['flips']), flip_area_frac=float(fs['flip_area_frac']),
               pixel_area_1024=float(m['pixel_area_1024']) if m.get('pixel_area_1024') is not None else 0.0)
    if direction_mode == 'radial':
        rad = sd.evaluate_radial_alignment(V, VT, F, FT, faces, D_map, center=radial_center)
        out['dir_cons'] = float(rad['dir_cons'])
        out['reverse_frac'] = float(rad['reverse_frac'])
        out['radial_center'] = list(rad['center'])
    return out


def evaluate_solution(V, VT_base, F, FT, faces, D_map, res, corner_nodes=None,
                      direction_mode='parallel', radial_center=None):
    """评估 solve_dir_lscm 的解：corner_nodes=None 用 3D 顶点编号（头发原口径），否则用 UV 角点编号。"""
    faces = sorted(int(x) for x in faces)
    if corner_nodes is None:
        uvVT = np.zeros((len(V), 2), dtype=float)
        for v in res['vid']:
            uvVT[int(v)] = res['uv'][int(v)]
        return evaluate_uv(V, uvVT, F, F, faces, D_map,
                           direction_mode=direction_mode, radial_center=radial_center)
    vt = np.array(VT_base, dtype=float, copy=True)
    for nd, uv in res['uv'].items():
        vt[int(nd)] = uv
    return evaluate_uv(V, vt, F, FT, faces, D_map,
                       direction_mode=direction_mode, radial_center=radial_center)


def chart_quality_pass(m, policy=None):
    """语义质量门：方向一致性达标、反转率不超、且作为清洁候选时翻面为 0。"""
    p = dict(DEFAULT_POLICY)
    if policy:
        p.update(policy)
    if m is None:
        return False
    if m.get('dir_cons', -1.0) < p['quality_dir']:
        return False
    if m.get('reverse_frac', 1.0) > p['quality_rev']:
        return False
    if p.get('flip_gate', True) and int(m.get('flips', 0)) > 0:
        return False
    return True


def distortion_guard(m, base, policy=None):
    """LSCM/剪裁候选相对基线的畸变与翻面护栏（旋转候选天然满足）。"""
    p = dict(DEFAULT_POLICY)
    if policy:
        p.update(policy)
    # 零 UV 面积 chart（如尚未补位的零 UV 面）没有畸变分位（None）——直接判护栏不通过，
    # 不能与 float 相乘/比较（会 TypeError 崩掉整个候选调度）。
    m95, m99 = m.get('dist_p95'), m.get('dist_p99')
    b95, b99 = base.get('dist_p95'), base.get('dist_p99')
    p95_ok = (m95 is not None and b95 is not None
              and float(m95) <= max(p['p95_floor'], float(b95) * p['p95_factor']))
    p99_ok = (m99 is not None and b99 is not None
              and float(m99) <= max(p['p99_floor'], float(b99) * p['p99_factor']))
    flip_ok = (m.get('flip_area_frac', 0.0) <= max(base.get('flip_area_frac', 0.0) + p['flip_area_slack'], p['flip_area_floor'])
               and int(m.get('flips', 0)) <= int(base.get('flips', 0)))
    return dict(p95_ok=bool(p95_ok), p99_ok=bool(p99_ok), flip_ok=bool(flip_ok),
                ok=bool(p95_ok and p99_ok and flip_ok))


def optimal_rigid_rotation(V, VT, F, FT, faces, D_map, direction_mode='parallel', radial_center=None):
    """零畸变代价的刚体最优旋转候选：对齐面积加权平均 3D→UV 方向到 +V。"""
    faces = sorted(int(x) for x in faces)
    alpha = float(core.chart_align_angle(V, VT, F, FT, faces, D_map))
    vt = np.array(VT, dtype=float, copy=True)
    ids = core.rotate_faces_uv(vt, F, FT, faces, alpha)
    m = evaluate_uv(V, vt, F, FT, faces, D_map, direction_mode=direction_mode, radial_center=radial_center)
    return dict(kind='rotation', name='rotation', angle=alpha, angle_deg=float(np.degrees(alpha)),
                vt=vt, changed_vt=[int(x) for x in ids], metrics=m)


def _default_solve(V, VT_base, F, FT, faces, D_map, s, lam, corner_nodes=None, target_uv_dirs=None, **kw):
    res = sd.solve_dir_lscm(V, F, faces, D_map, s, lam=lam, corner_nodes=corner_nodes,
                            target_uv_dirs=target_uv_dirs, **kw)
    if res is None:
        return None
    m = evaluate_solution(V, VT_base, F, FT, faces, D_map, res, corner_nodes=corner_nodes)
    vt = np.array(VT_base, dtype=float, copy=True)
    if corner_nodes is None:
        for fi in faces:
            for v, t in zip(F[fi], FT[fi]):
                vt[int(t)] = res['uv'][int(v)]
    else:
        for nd, uv in res['uv'].items():
            vt[int(nd)] = uv
    return dict(kind='lscm', name='lscm_lam%s' % lam, lam=lam, res=res, vt=vt,
                changed_vt=sorted({int(t) for fi in faces for t in FT[fi]}), metrics=m)


def pareto_front(candidates):
    """候选非支配筛选：方向一致性/反转率/畸变 p95,p99/翻面 五目标。"""
    def vec(c):
        m = c['metrics']
        return (float(m.get('dir_cons', 0.0)), -float(m.get('reverse_frac', 1.0)),
                -float(m.get('dist_p95', 1e9)), -float(m.get('dist_p99', 1e9)), -float(m.get('flips', 0)))
    out = []
    for i, a in enumerate(candidates):
        va = vec(a)
        dominated = False
        for j, b in enumerate(candidates):
            if i == j:
                continue
            vb = vec(b)
            if all(vb[k] >= va[k] - 1e-12 for k in range(5)) and any(vb[k] > va[k] + 1e-12 for k in range(5)):
                dominated = True
                break
        if not dominated:
            out.append(a)
    return out


def schedule_chart_strategy(V, VT, F, FT, faces, D_map, s=None, policy=None,
                            structure=None, radial_center=None,
                            solve_fn=None, solve_lambdas=None, corner_nodes=None,
                            solver_kwargs=None, cut_candidates=None):
    """自适应调度单 chart：L0 保留/径向保留 → L1 刚性旋转 → L2/L3 方向 LSCM → L4 剪裁候选 → 回退。"""
    p = dict(DEFAULT_POLICY)
    if policy:
        p.update(policy)
    faces = sorted(int(x) for x in faces)
    solver_kwargs = dict(solver_kwargs or {})
    base = evaluate_uv(V, VT, F, FT, faces, D_map)
    candidates = [dict(kind='baseline', name='baseline', metrics=base)]
    plan = dict(faces=len(faces), base=base, candidates=candidates, policy=dict(p))

    # 径向（扇环）结构：自然扇环先评估径向对齐，达标则直接保留
    if structure == 'radial':
        rc = radial_center
        if rc is None:
            rc = sd.fit_uv_radial_center(VT, F, FT, faces)
        rm = evaluate_uv(V, VT, F, FT, faces, D_map, direction_mode='radial', radial_center=rc)
        rec = dict(kind='baseline_radial', name='keep_radial', metrics=rm)
        candidates.append(rec)
        if chart_quality_pass(rm, p):
            plan.update(decision='keep_radial', gate_pass=True, selected=rec,
                        radial_center=[float(rc[0]), float(rc[1])], reason='radial_quality_pass')
            return plan

    # L0 原始 UV 已满足语义质量门
    if chart_quality_pass(base, p):
        plan.update(decision='keep', gate_pass=True, selected=candidates[0], reason='baseline_quality_pass')
        return plan

    # L1 零畸变代价刚性旋转（径向结构不优先旋转；扇环先保持自然参数化）
    rot = None
    if structure != 'radial':
        rot = optimal_rigid_rotation(V, VT, F, FT, faces, D_map)
        candidates.append(rot)
        if chart_quality_pass(rot['metrics'], p):
            plan.update(decision='rotate', gate_pass=True, selected=rot, reason='rigid_rotation_quality_pass')
            return plan

    # L2/L3 固定拓扑方向约束 LSCM（自适应 λ：首个通过者即停，不做全网格盲扫）
    lscm_used = 0
    if (solve_fn is not None) or (s is not None):
        lambdas = tuple(solve_lambdas if solve_lambdas is not None else p['lambdas'])
        for lam in lambdas:
            lscm_used += 1
            if solve_fn is not None:
                try:
                    cand = solve_fn(V, VT, F, FT, faces, D_map, s, lam=lam, corner_nodes=corner_nodes, **solver_kwargs)
                except TypeError:
                    cand = solve_fn(V, VT, F, FT, faces, D_map, s, lam=lam)
            else:
                cand = _default_solve(V, VT, F, FT, faces, D_map, s, lam,
                                      corner_nodes=corner_nodes, **solver_kwargs)
            if cand is None:
                continue
            if 'metrics' not in cand:
                cand['metrics'] = evaluate_solution(V, VT, F, FT, faces, D_map, cand['res'],
                                                    corner_nodes=corner_nodes)
            cand.setdefault('kind', 'lscm')
            cand.setdefault('name', 'lscm_lam%s' % lam)
            cand['lam'] = lam
            cand['guard'] = distortion_guard(cand['metrics'], base, p)
            candidates.append(cand)
            if cand['guard']['ok'] and chart_quality_pass(cand['metrics'], p):
                plan.update(decision='lscm', gate_pass=True, selected=cand, lscm_solves=lscm_used,
                            reason='direction_lscm_quality_pass')
                return plan
    plan['lscm_solves'] = lscm_used

    # L4 剪裁候选：只有前面全部失败时才评估；剪裁候选格式 {'name','vt','changed_vt'[, 'metrics']}
    cut_clean = []
    for cut in (cut_candidates or []):
        cm = cut.get('metrics')
        if cm is None:
            cm = evaluate_uv(V, cut['vt'], F, FT, faces, D_map)
        g = distortion_guard(cm, base, p)
        rec = dict(kind='cut', name=cut.get('name', 'cut'), vt=cut['vt'],
                   changed_vt=cut.get('changed_vt', []), metrics=cm, guard=g)
        candidates.append(rec)
        if g['ok'] and chart_quality_pass(cm, p):
            cut_clean.append(rec)
    if cut_clean:
        best = max(cut_clean, key=lambda c: (c['metrics']['dir_cons'], -c['metrics']['dist_p95']))
        plan.update(decision='cut', gate_pass=True, selected=best, reason='semantic_cut_quality_pass')
        return plan

    # 无清洁候选：按不恶化护栏选 Pareto/得分最优的可行候选；否则回退基线
    feasible = []
    for c in candidates:
        m = c['metrics']
        if c['kind'] == 'baseline':
            continue
        if c['kind'] == 'baseline_radial':
            continue
        g = c.get('guard') or distortion_guard(m, base, p)
        if not g['ok']:
            continue
        dir_gain = m['dir_cons'] - base['dir_cons']
        rev_drop = base['reverse_frac'] - m['reverse_frac']
        flip_drop = base['flips'] - m['flips']
        if dir_gain >= p['fallback_dir_gain'] or rev_drop >= p['min_rev_drop'] or flip_drop > 0:
            feasible.append(c)
    if feasible:
        # 先去重同 kind，再在可行集取得分最高（方向增益优先、p95 代价惩罚）
        best = max(feasible, key=lambda c: (c['metrics']['dir_cons']
                                            - p['score_p95_weight'] * max(0.0, c['metrics']['dist_p95'] - base['dist_p95'])))
        fb_decision = 'rotate' if best['kind'] == 'rotation' else best['kind']
        plan.update(decision=fb_decision, gate_pass=chart_quality_pass(best['metrics'], p),
                    selected=best, reason='fallback_feasible_no_clean_candidate')
        return plan
    plan.update(decision='keep', gate_pass=chart_quality_pass(base, p),
                selected=candidates[0], reason='no_beneficial_candidate')
    return plan
