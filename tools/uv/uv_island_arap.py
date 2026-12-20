# -*- coding: utf-8 -*-
"""uv_island_arap.py — multi_arap 搜索状态、候选与接受阶段 helper。"""
from tools.uv import uv_params as _uv_params
from tools.uv.uv_island_base import (
    area,
    chart_percentiles,
    defaultdict,
    np,
    panels,
    patched_attr,
    path_initial,
    plan,
    sleeve_fit,
    untangle_seed,
    winding_ok,
)
from tools.uv.uv_island_local import local_weld
from tools.uv.uv_island_prog import (
    cone_linear_status,
    cone_releases,
    crown_moves,
    exchange_valid,
    exchange_weld,
    paid_slits,
    patch_weld,
    progressive_weld,
    root_turn_ok,
    sliding_weld,
)
from tools.uv.uv_island_slitcap import cap_fit, stretch_ok


_MULTI_ARAP_MISSING = object()
_MULTI_ARAP_DEFAULTS = {
    "limit": _MULTI_ARAP_MISSING, "delta": _MULTI_ARAP_MISSING, "steps": _MULTI_ARAP_MISSING,
    "relocate": 0, "depth": 0, "init": None, "candidate_id": None,
}
normalize_multi_arap_params = _uv_params.make_param_normalizer(
    _MULTI_ARAP_DEFAULTS, "multi_arap")
_MULTI_ARAP_LEGACY_KEYS = ("limit", "delta", "steps", "relocate", "depth", "init", "candidate_id")


def _init_multi_arap_state(state):
    """初始化多 chart ARAP 的 paid 边、归属、发丝场与统计行。"""
    v = state['v']; f = state['f']; edges = state['edges']; adjacent = state['adjacent']
    regions = state['regions']; layout = state['layout']
    paid = {tuple(sorted(e)) for e, p in zip(edges, adjacent) if len(p) == 2}
    owner = np.full(len(f), -1)
    fields = []
    for j, ids in enumerate(regions.values()):
        owner[ids] = j
        fields.append(plan.cut.hair.field(v, f, ids))
    row = dict(accepted=0, trials=0, picks=[], rejected=defaultdict(int))
    state.update(paid=paid, owner=owner, fields=fields, row=row)
    return paid, owner, fields, row


def _prepare_multi_arap_chart(state, owner, fields, label):
    """筛选单个 chart 并缓存其初始角度/发丝场；不合法或 relocate 不适用时返回 None。"""
    v = state['v']; f = state['f']; layout = state['layout']
    labels = state['labels']; weights = state['weights']; regions = state['regions']
    relocate = state['relocate']
    ids = np.flatnonzero(labels == label)
    ref = layout[ids].copy()
    if (len(ids) < 3 or np.any(weights[ids] <= 0) or np.ptp(owner[ids])
            or np.any(np.linalg.det(ref[:, 1:] - ref[:, :1]) <= 1e-14)):
        return None
    group = owner[ids[0]]
    if relocate and (group < 0 or list(regions)[group] != 'cap'):
        return None
    chart = dict(ids=ids, ref=ref, group=group, field=None, hair=None,
                 samples=None, initial=None, local=None)
    if group >= 0:
        field = fields[group]
        hair = plan.cut.hair
        try:
            samples, initial, _ = hair.angles(v, f, ids, layout, field)
        except ValueError:
            return None
        chart.update(field=field, hair=hair, samples=samples, initial=initial,
                     local={k: field[i] for k, i in enumerate(ids)})
    return chart


def _multi_arap_chart_moves(state, chart, old):
    """计算当前 chart 的流向约束与候选移动序列。"""
    v = state['v']; f = state['f']; layout = state['layout']
    relocate = state['relocate']; depth = state['depth']; paid = state['paid']
    ids = chart['ids']; hair = chart['hair']; field = chart['field']
    samples = chart['samples']; initial = chart['initial']
    flow = turn_flow = None
    if relocate:
        flow = np.zeros((len(ids), 2))
        forward = abs(initial) <= np.pi/2
        angles = hair.angles(v, f, ids, layout, field)[1][forward]
        flow[np.searchsorted(ids, samples[forward])] = np.stack(
            (np.sin(angles), -np.cos(angles)), axis=1)
        if depth:
            turn_flow = np.zeros_like(flow)
            current = hair.angles(v, f, ids, layout, field)[1]
            turn_flow[np.searchsorted(ids, samples)] = np.stack(
                (np.sin(current), -np.cos(current)), axis=1)
        moves = crown_moves(v, f[ids], old, paid, relocate, depth)
    else:
        moves = ((gain, mesh, 'prefix') for gain, mesh in paid_slits(v, f[ids], old, paid))
    return flow, turn_flow, moves


def _prepare_multi_arap_candidate(state, chart, cand):
    """准备单个候选的 seed/trace；返回 False 表示该候选应跳过。"""
    v = state['v']; f = state['f']; layout = state['layout']
    paid = state['paid']; row = state['row']; init = state['init']
    candidate_id = state['candidate_id']; ids = chart['ids']
    old = cand['old']; mesh = cand['mesh']; gain = cand['gain']
    flow = cand['flow']; turn_flow = cand['turn_flow']
    seed = None
    if candidate_id is not None and row['trials'] != candidate_id:
        row['skipped'] = row.get('skipped', 0) + 1
        return False
    continuing = init in ('progressive', 'sliding', 'patch', 'exchange')
    cand['continuing'] = continuing
    if continuing:
        trace = dict(candidate=row['trials'], gain_mm=float(gain * 1000))
        row.setdefault('progressive', []).append(trace)
        cand['trace'] = trace
        if init == 'exchange':
            choices = exchange_weld(v, f[ids], old, paid, mesh, turn_flow, flow, trace, ids)
            selected = next(choices, None)
            if selected is not None:
                gain, mesh, seed, guard, exchange, run = selected
                trace['stop'] = 'closed seed'
                cand.update(mesh=mesh, seed=seed, guard=guard, exchange=exchange, run=run)
        elif init == 'patch':
            seed = patch_weld(mesh, old, turn_flow, flow, trace, ids, v[f[ids]])
        elif init == 'sliding':
            seed = sliding_weld(mesh, old, turn_flow, flow, trace, ids)
        else:
            seed = progressive_weld(mesh, old, turn_flow, flow, trace)
        if seed is None:
            row['rejected']['continuation'] += 1
            return False
    elif init and init not in ('safe', 'safe-area', 'safe-tail', 'safe-cone'):
        try:
            seed = path_initial(v, f[ids], mesh, old, init)
        except (ValueError, np.linalg.LinAlgError) as exc:
            row['rejected']['seed'] += 1
            row.setdefault('seed_errors', defaultdict(int))[str(exc)] += 1
            return False
    cand['gain'] = gain
    cand['seed'] = seed
    return True


def _multi_arap_safe_retry(state, chart, cand, attempt):
    """safe 系列模式在 orientation_or_zero_area 时的 untangle/tail 压力重试。"""
    v = state['v']; f = state['f']; layout = state['layout']
    weights = state['weights']; labels = state['labels']
    limit = state['limit']; delta = state['delta']; init = state['init']; row = state['row']
    ids = chart['ids']; ref = chart['ref']
    old = cand['old']; mesh = cand['mesh']; flow = cand['flow']; turn_flow = cand['turn_flow']
    strength = attempt['strength']; trial = attempt['trial']; reason = attempt['reason']
    record = attempt['record']; bounds = attempt['bounds']
    counts = row.setdefault('safe_steps', defaultdict(int))
    counts['attempts'] += 1
    start = untangle_seed(mesh, old, trial)
    if np.any(np.linalg.det(start[mesh[:, 1:]] - start[mesh[:, :1]]) <= 0):
        try:
            start = path_initial(v, f[ids], mesh, old, 'tutte')
            counts['tutte'] += 1
        except (ValueError, np.linalg.LinAlgError):
            counts['no_seed'] += 1
            start = None
    if start is not None:
        trial = local_weld(mesh, old, 16, True, growth_uv=flow, straighten=strength,
                           turn_flow=turn_flow, seed=start, safe=True,
                           world_area=weights[ids] if init != 'safe' else None)
        signed = np.linalg.det(trial[:, 1:] - trial[:, :1])
        counts['nonpositive'] += int(signed.min() <= 0)
        reason = panels.rejection_reason(weights[ids], trial, limit)
        counts[reason or 'geometry_pass'] += 1
        if init in ('safe-tail', 'safe-cone') and not reason and not stretch_ok(
                weights[ids], ref, trial, labels[ids], delta):
            bounds = chart_percentiles(weights[ids], ref) + delta
            record = dict(candidate=row['trials'], strength=strength, limits=bounds.tolist(),
                          before=chart_percentiles(weights[ids], trial).tolist(), attempts=[])
            row.setdefault('tail_trials', []).append(record)
            start[mesh] = trial
            for pressure in (5000., 30000.):
                candidate = local_weld(mesh, old, 16, True, growth_uv=flow, straighten=strength,
                                       turn_flow=turn_flow, seed=start, safe=True,
                                       world_area=weights[ids], tail=(bounds, pressure))
                reject = panels.rejection_reason(weights[ids], candidate, limit)
                if not reject and not stretch_ok(weights[ids], ref, candidate, labels[ids], delta):
                    reject = 'stretch'
                record['attempts'].append(dict(pressure=pressure, reason=reject,
                    after=chart_percentiles(weights[ids], candidate).tolist()))
                if not reject:
                    trial = candidate
                    break
    attempt.update(trial=trial, reason=reason, record=record, bounds=bounds)


def _multi_arap_cap_fit(state, chart, cand, attempt):
    """对非 sleeve chart 做 cap_fit 与方向保持校验，并累加 record 诊断信息。"""
    v = state['v']; f = state['f']; layout = state['layout']
    ids = chart['ids']; field = chart['field']; hair = chart['hair']
    samples = chart['samples']; initial = chart['initial']; local = chart['local']
    trial = attempt['trial']; record = attempt['record']
    attempt['current'] = None
    attempt['prev'] = None
    if chart['group'] < 0:
        attempt['trial'] = patched_attr("tools.uv.uv_island_coarsen", "sleeve_fit", sleeve_fit)(chart['ref'], trial, state['weights'][ids])
        return
    try:
        prev = hair.stats(*hair.angles(v, f, ids, layout, field)[1:])
        trial, stats = cap_fit(v, f, ids, trial, field, prev,
                               initial if record is not None or cand['continuing'] else None)
        indices, current, _ = hair.angles(v, f[ids], np.arange(len(ids)), trial, local)
        attempt['current'] = current
        attempt['prev'] = prev
        if record is not None and current.shape == initial.shape:
            turn = abs(np.angle(np.exp(1j * (current - initial))))
            peak = int(np.argmax(turn))
            record.update(max_turn_deg=float(np.rad2deg(turn[peak])),
                          new_reverse=int(np.sum((abs(initial) <= np.pi/2) & (abs(current) > np.pi/2))),
                          direction_delta={k: float(stats[k] - prev[k]) for k in ('error_deg', 'rev90', 'rev120')},
                          peak_face=int(samples[peak]),
                          peak_before_deg=float(np.degrees(initial[peak])),
                          peak_after_deg=float(np.degrees(current[peak])),
                          peak_reversed=bool(abs(initial[peak]) > np.pi/2),
                          reversed_before=int(np.sum(abs(initial) > np.pi/2)),
                          reversed_after=int(np.sum(abs(current) > np.pi/2)))
        if (not np.array_equal(samples, ids[indices]) or not root_turn_ok(initial, current)
                or any(stats[k] > prev[k] + 1e-10 for k in ('error_deg', 'rev90', 'rev120'))):
            trial = None
    except ValueError:
        trial = None
    attempt['trial'] = trial


def _multi_arap_try_cone(state, chart, cand, attempt):
    """safe-cone 方向失败后的 cone_releases 逐项释放尝试；返回 (trial, gain)。"""
    v = state['v']; f = state['f']; layout = state['layout']
    weights = state['weights']; labels = state['labels']
    limit = state['limit']; delta = state['delta']; paid = state['paid']
    ids = chart['ids']; ref = chart['ref']; field = chart['field']; hair = chart['hair']
    samples = chart['samples']; initial = chart['initial']; local = chart['local']
    old = cand['old']; mesh = cand['mesh']; flow = cand['flow']; turn_flow = cand['turn_flow']
    gain = cand['gain']; trial = attempt['trial']; record = attempt['record']
    current = attempt['current']; prev = attempt['prev']; bounds = attempt['bounds']
    peak = int(np.argmax(abs(np.angle(np.exp(1j * (current - initial))))))
    face = int(samples[peak])
    detail = record['cone'] = dict(face=face, before_deg=float(np.degrees(initial[peak])),
        after_deg=float(np.degrees(current[peak])), gain_mm=float(gain * 1000), tests=[])
    for top, net, extra in cone_releases(v, f[ids], old, mesh, paid,
                                         int(np.searchsorted(ids, face)), gain, detail):
        test = dict(extra=extra, net_mm=float(net * 1000))
        detail['tests'].append(test)
        test['linear_status'] = cone_linear_status(top, old, turn_flow, flow)
        if test['linear_status'] == 2:
            test['reason'] = 'infeasible direction planes'
            continue
        try:
            q = local_weld(top, old, 16, True, growth_uv=flow, turn_flow=turn_flow, safe=True,
                           world_area=weights[ids], tail=(bounds, 5000.), hard_cone=True)
            why = panels.rejection_reason(weights[ids], q, limit)
            if not why and not stretch_ok(weights[ids], ref, q, labels[ids], delta):
                why = 'stretch'
            if why:
                test['reason'] = why
                continue
            q, stats = cap_fit(v, f, ids, q, field, prev, initial)
            ii, ang, _ = hair.angles(v, f[ids], np.arange(len(ids)), q, local)
            if (not np.array_equal(samples, ids[ii]) or not root_turn_ok(initial, ang)
                    or any(stats[k] > prev[k] + 1e-10 for k in ('error_deg', 'rev90', 'rev120'))):
                test['reason'] = 'direction'
                continue
            if not winding_ok(v, f[ids], q):
                test['reason'] = 'winding'
                continue
            trial, gain = q, net
            test['reason'] = 'pass'
            break
        except ValueError as exc:
            test['reason'] = str(exc)
    return trial, gain


def _accept_multi_arap_trial(state, chart, cand, trial, kind):
    """校验 winding/exchange 并写入 layout 与统计；返回 False 表示拒绝。"""
    v = state['v']; f = state['f']; layout = state['layout']; row = state['row']
    relocate = state['relocate']; depth = state['depth']; init = state['init']
    ids = chart['ids']; ref = chart['ref']
    if not winding_ok(v, f[ids], trial):
        row['rejected']['winding'] += 1
        return False
    if init == 'exchange':
        import uv_cut_relocation as cut
        normalized = trial * np.sqrt(area(ref) / area(trial))
        _, edge_list, corners = cut.network(f[ids], cand['old'], state['paid'])
        actual = cut.gaps(normalized, corners)
        expected = (np.diff(cand['mesh'].ravel()[corners], axis=2) != 0).any((1, 2))
        if not np.array_equal(actual, expected) or not exchange_valid(cand['old'], normalized,
                                                                     cand['guard'], cand['run']):
            row['rejected']['exchange'] += 1
            return False
        cand['trace']['stop'] = 'accepted'
    layout[ids] = (trial - trial.mean((0, 1))) * np.sqrt(area(ref) / area(trial))
    row['accepted'] += 1
    row['picks'].append(dict(first_face=int(ids[0]), length=cand['gain'], hair=bool(chart['group'] >= 0)))
    if relocate:
        row['picks'][-1]['kind'] = kind
        if depth:
            row['picks'][-1]['straighten'] = cand['strength']
    return True


def multi_arap(v, f, layout, labels, weights, edges, adjacent, regions, *legacy, params=None, **overrides):
    """Greedy best feasible prefix per chart, rebuilding remaining paths after each weld."""
    cfg = normalize_multi_arap_params(params, **overrides)
    if len(legacy) > len(_MULTI_ARAP_LEGACY_KEYS):
        raise TypeError('multi_arap() takes at most %d positional config arguments' % len(_MULTI_ARAP_LEGACY_KEYS))
    for key, value in zip(_MULTI_ARAP_LEGACY_KEYS, legacy):
        cfg[key] = value
    missing = [k for k in ('limit', 'delta', 'steps') if cfg[k] is _MULTI_ARAP_MISSING]
    if missing:
        raise TypeError('multi_arap() missing required arguments: %s' % ', '.join(missing))
    limit = cfg["limit"]; delta = cfg["delta"]; steps = cfg["steps"]
    relocate = cfg["relocate"]; depth = cfg["depth"]; init = cfg["init"]; candidate_id = cfg["candidate_id"]
    state = dict(v=v, f=f, layout=layout, labels=labels, weights=weights, edges=edges,
                 adjacent=adjacent, regions=regions)
    state.update(cfg)
    paid, owner, fields, row = _init_multi_arap_state(state)
    layout = state['layout']
    for label in np.unique(labels):
        chart = _prepare_multi_arap_chart(state, owner, fields, label)
        if chart is None:
            continue
        for _ in range(steps):
            old = layout[chart['ids']]
            flow, turn_flow, moves = _multi_arap_chart_moves(state, chart, old)
            for gain, mesh, kind in moves:
                if relocate:
                    row[kind] = row.get(kind, 0) + 1
                row['trials'] += 1
                cand = dict(old=old, mesh=mesh, gain=gain, flow=flow, turn_flow=turn_flow,
                            continuing=False, seed=None, trace=None, guard=None,
                            exchange=None, run=None, strength=0., kind=kind)
                if not _prepare_multi_arap_candidate(state, chart, cand):
                    continue
                failure = 'direction'
                trial = None
                for strength in ((0., .01, .04, .15) if depth else (0.,)):
                    if strength:
                        row['direction_retries'] = row.get('direction_retries', 0) + 1
                    attempt = dict(strength=strength, record=None, bounds=None,
                                   trial=None, reason=None, current=None, prev=None)
                    attempt['trial'] = local_weld(mesh, cand['old'], 16, True, growth_uv=cand['flow'],
                                                  straighten=strength, turn_flow=cand['turn_flow'],
                                                  seed=cand['seed'], safe=cand['continuing'],
                                                  hard_cone=cand['continuing'])
                    attempt['reason'] = panels.rejection_reason(weights[chart['ids']], attempt['trial'], limit)
                    if init in ('safe', 'safe-area', 'safe-tail', 'safe-cone') and attempt['reason'] == 'orientation_or_zero_area':
                        _multi_arap_safe_retry(state, chart, cand, attempt)
                    trial = attempt['trial']; reason = attempt['reason']
                    if reason:
                        if depth:
                            row.setdefault('geometry_detail', defaultdict(int))[reason] += 1
                        failure = 'geometry'
                        trial = None
                        break
                    if not stretch_ok(weights[chart['ids']], chart['ref'], trial, labels[chart['ids']], delta):
                        failure = 'stretch'
                        trial = None
                        break
                    cand['strength'] = strength
                    _multi_arap_cap_fit(state, chart, cand, attempt)
                    trial = attempt['trial']; record = attempt['record']
                    if record is not None:
                        record['direction_pass'] = trial is not None
                    if init == 'safe-cone' and record is not None and not strength and trial is None and 'max_turn_deg' in record:
                        trial, cand['gain'] = _multi_arap_try_cone(state, chart, cand, attempt)
                    if trial is not None:
                        break
                if trial is None:
                    row['rejected'][failure] += 1
                    continue
                if not _accept_multi_arap_trial(state, chart, cand, trial, kind):
                    continue
                break
            else:
                break
    if candidate_id is not None and not row.get('progressive'):
        raise ValueError('requested candidate not found in this search')
    print(row['trials'], row['accepted'], dict(row['rejected']), flush=True)
    return row
