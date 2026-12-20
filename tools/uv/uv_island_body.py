# -*- coding: utf-8 -*-
"""uv_island_body.py — body_exchange 候选队列、试解与报告摘要。"""
from dataclasses import dataclass
from tools.uv.uv_island_base import (
    _natural_crease_mask,
    area,
    defaultdict,
    detail_regions,
    garment_axes,
    garment_turn,
    groups,
    np,
    panels,
    patched_attr,
    plan,
    sleeve_fit,
    uv_island_count,
    winding_ok,
)
from tools.uv.uv_island_local import local_weld
from tools.uv.uv_island_prog import root_turn_ok
from tools.uv.uv_island_slitcap import cap_fit, stretch_ok


def _init_body_exchange_state(ctx):
    """装配 body_exchange 的初始上下文：hair 场、区域归属、guard 与可见性。"""
    from tools.uv import uv_cut_relocation as cut
    v = ctx["v"]; f = ctx["f"]; layout = ctx["layout"]; labels = ctx["labels"]
    edges = ctx["edges"]; adjacent = ctx["adjacent"]; regions = ctx["regions"]; parts = ctx["parts"]
    garment = ctx["garment"]; release = ctx["release"]
    paid = {tuple(sorted(e)) for e, p in zip(edges, adjacent) if len(p) == 2}
    owner = np.full(len(f), -1)
    fields = []
    hair = plan.cut.hair
    for j, ids in enumerate(regions.values()):
        owner[ids] = j
        fields.append(hair.field(v, f, ids))
    row = dict(accepted=0, trials=0, picks=[], rejected=defaultdict(int), charts=[], sigma_floor=.5)
    parts = parts.astype(object)
    for name, ids in regions.items():
        parts[ids] = name
    for name, ids in patched_attr("tools.uv.uv_island_coarsen", "detail_regions", detail_regions)(v, f, adjacent, parts, parts != 'other').items():
        parts[ids] = name
    guards = garment_axes(v, f, parts, layout) if garment else None
    visible_edges = None
    current_charts = None
    if release:
        from tools.uv import uv_seam_metrics as metrics
        unit = 1000. if np.abs(v).max() < 10 else 1.
        visible, _ = metrics.visible_faces(v[:, [2, 1, 0]] * [-unit, unit, unit], f, res=512)
        visible_edges = {tuple(sorted(e)): bool(visible[pair].any())
                         for e, pair in zip(edges, adjacent) if len(pair) == 2}
        current_charts = uv_island_count(layout, f, edges, adjacent)
    return dict(cut=cut, hair=hair, paid=paid, owner=owner, fields=fields, row=row, parts=parts,
                guards=guards, visible_edges=visible_edges, current_charts=current_charts,
                queue=[], chart_labels=np.unique(labels), too_small=0)


def _queue_body_exchange_options(ctx, st):
    """逐 chart 预筛并生成 slit exchange 候选队列，写入 st['queue'] 与日志。"""
    v = ctx["v"]; f = ctx["f"]; layout = ctx["layout"]; labels = ctx["labels"]
    weights = ctx["weights"]; edges = ctx["edges"]; adjacent = ctx["adjacent"]
    regions = ctx["regions"]; parts = ctx["parts"]; garment = ctx["garment"]
    release = ctx["release"]; budget_summary = ctx["budget_summary"]
    cut = st["cut"]; paid = st["paid"]; owner = st["owner"]; hair = st["hair"]
    fields = st["fields"]; guards = st["guards"]; visible_edges = st["visible_edges"]; row = st["row"]
    queue = st["queue"]
    too_small = 0
    for label in st["chart_labels"]:
        ids = np.flatnonzero(labels == label)
        old = layout[ids]
        if len(ids) < 3:
            if budget_summary:
                too_small += 1
            continue
        base, ee, cc = cut.network(f[ids], old, paid)
        before = cut.gaps(old, cc)
        if not before.any():
            continue
        group = owner[ids[0]]
        name = list(regions)[group] if group >= 0 else str(parts[ids[0]])
        length = np.linalg.norm(np.diff(v[ee], axis=1)[:, 0], axis=1)
        old_length = length[before].sum()
        rec = dict(label=int(label), region=name, faces=len(ids), old_mm=float(old_length * 1000),
                   options=0, tests=[])
        row['charts'].append(rec)
        if np.ptp(owner[ids]) or np.any(weights[ids] <= 0) or np.any(np.linalg.det(old[:, 1:] - old[:, :1]) <= 1e-14):
            rec['skip'] = 'mixed hair or invalid rest'
            continue
        fold = _natural_crease_mask(v, f[ids], cc)
        rec['semantic'] = garment and name in ('sleeve', 'skirt', 'lower_body', 'footwear')
        rec['release'] = bool(release and name in ('skirt', 'lower_body', 'footwear'))
        if release and not rec['release']:
            rec['skip'] = 'outside joint release regions'
            continue
        floor = cut.weld_turn_floor(old, cc)
        rec['blocked_prefixes'] = 0

        def screen(closed):
            if group < 0 and not rec["semantic"] and np.any(floor[closed] > 5.000001):
                rec['blocked_prefixes'] += 1
                return False
            return True

        if rec['release']:
            release_mask = np.array([not visible_edges.get(tuple(sorted(e)), True) for e in ee])
            ctx = cut.CutPathContext(f[ids], old, base, cc, length, fold)
            options = cut.joint_release(ctx, release_mask,
                                        budget=4, min_depth=3, max_depth=8, pairs=1, screen=screen)
        else:
            ctx = cut.CutPathContext(f[ids], old, base, cc, length, fold)
            options = cut.crease_paths(ctx, 2, 12, min_depth=1, screen=screen)
        for option in options:
            if rec['release']:
                _, top, depth, closed, groups = option
            else:
                _, top, _ = option
                depth, groups = 0, 1
            after = cut.split_edges(top, cc)
            gain = float(old_length - length[after].sum())
            if gain <= 0 or not np.any(after & ~before):
                continue
            rec['options'] += 1
            rec.setdefault('best_mm', gain * 1000)
            queue.append((gain, ids, rec, top, cc, before, after, depth, groups))
    st["too_small"] = too_small


def _run_body_exchange_trials(ctx, st):
    """按实测增益依次执行候选 trial，更新 layout 并汇总 body_exchange 日志。"""
    v = ctx["v"]; f = ctx["f"]; layout = ctx["layout"]; labels = ctx["labels"]
    weights = ctx["weights"]; edges = ctx["edges"]; adjacent = ctx["adjacent"]
    release = ctx["release"]; budget_summary = ctx["budget_summary"]; budget = ctx["budget"]
    cut = st["cut"]; hair = st["hair"]; owner = st["owner"]; fields = st["fields"]
    guards = st["guards"]; row = st["row"]; queue = st["queue"]
    current_charts = st["current_charts"]
    row['options'] = len(queue)
    used = set()
    for gain, ids, rec, top, cc, before, after, depth, groups in sorted(queue, key=lambda q: -q[0]):
        if row['trials'] >= budget:
            break
        if rec['label'] in used:
            continue
        row['trials'] += 1
        item = dict(net_mm=gain * 1000, closed=int(sum(before & ~after)), opened=int(sum(after & ~before)))
        if rec['release']:
            item.update(release_edges=depth, closed_groups=groups)
        rec['tests'].append(item)
        group = owner[ids[0]]
        old = layout[ids]
        axis = flow = None
        try:
            if group >= 0:
                field = fields[group]
                samples, initial, w = hair.angles(v, f, ids, layout, field)
                prev = hair.stats(initial, w)
                axis = np.zeros((len(ids), 2))
                axis[np.searchsorted(ids, samples)] = np.stack((np.sin(initial), -np.cos(initial)), axis=1)
                flow = axis.copy()
                flow[flow[:, 1] > 0] = 0
            guard = guards[ids] if rec["semantic"] else None
            if rec['release'] and guard is not None:
                trial = patched_attr("tools.uv.uv_island_coarsen", "local_weld", local_weld)(top, old, 24, True, guard=guard, growth_uv=flow, turn_flow=axis,
                                   sigma_floor=.5, safe=True)
            else:
                trial = patched_attr("tools.uv.uv_island_coarsen", "local_weld", local_weld)(top, old, 6, True, guard=guard, direction_weight=50000 if group < 0 else 0,
                                   growth_uv=flow, turn_flow=axis, sigma_floor=.5,
                                   straighten=.15 if group >= 0 else 0.)
            trial = (trial - trial.mean((0, 1))) * np.sqrt(area(old) / area(trial))
            jac = np.linalg.solve(old[:, 1:] - old[:, :1], trial[:, 1:] - trial[:, :1])
            sv = np.linalg.svd(jac, compute_uv=False)
            item.update(sigma_min=float(sv.min()), condition=float((sv[:, 0] / np.maximum(sv[:, 1], 1e-30)).max()))
            if sv.min() < .5 or item['condition'] > 8:
                raise ValueError('strain')
            if guard is not None:
                item['axis_deg'] = garment_turn(old, trial, guard)
                if item['axis_deg'] > 5:
                    raise ValueError('garment_direction')
            elif group < 0:
                trial = patched_attr("tools.uv.uv_island_coarsen", "sleeve_fit", sleeve_fit)(old, trial, weights[ids])
                if trial is None:
                    raise ValueError('texture_direction')
            else:
                trial, stats = cap_fit(v, f, ids, trial, field, prev, initial)
                local = {k: field[i] for k, i in enumerate(ids)}
                ii, ang, _ = hair.angles(v, f[ids], np.arange(len(ids)), trial, local)
                if (not np.array_equal(samples, ids[ii]) or not root_turn_ok(initial, ang)
                        or any(stats[k] > prev[k] + 1e-10 for k in ('error_deg', 'rev90', 'rev120'))):
                    raise ValueError('root_direction')
            reason = panels.rejection_reason(weights[ids], trial, ctx["limit"])
            if reason:
                raise ValueError(reason)
            if not patched_attr("tools.uv.uv_island_coarsen", "stretch_ok", stretch_ok)(weights[ids], old, trial, labels[ids], ctx["delta"]):
                raise ValueError('stretch')
            if not patched_attr("tools.uv.uv_island_coarsen", "winding_ok", winding_ok)(v, f[ids], trial):
                raise ValueError('winding')
            if not np.array_equal(cut.gaps(trial, cc), after):
                raise ValueError('gap mismatch')
            if release:
                layout[ids] = trial
                grown = uv_island_count(layout, f, edges, adjacent)
                if grown > current_charts:
                    layout[ids] = old
                    raise ValueError('chart_growth')
                current_charts = grown
        except (ValueError, np.linalg.LinAlgError) as exc:
            item['reason'] = str(exc)
            row['rejected'][str(exc)] += 1
            continue
        if not release:
            layout[ids] = trial
        used.add(rec['label'])
        row['accepted'] += 1
        row['picks'].append(dict(first_face=int(ids[0]), region=rec['region'], length=gain))
        item['reason'] = 'accepted'
    if budget_summary:
        row['budget_summary'] = _body_exchange_summary(row, budget, len(st["chart_labels"]), st["too_small"])
    print(row['options'], row['trials'], row['accepted'], dict(row['rejected']), flush=True)
    return row


@dataclass
class BodyExchangeContext:
    """Geometry and options for global paid-slit exchange search."""
    v: object
    f: object
    layout: object
    labels: object
    weights: object
    edges: object
    adjacent: object
    regions: object
    parts: object
    limit: object
    delta: object
    budget: object
    garment: bool = False
    release: bool = False
    budget_summary: bool = False


def body_exchange(ctx):
    '''Rank paid slit exchanges globally. Disjoint charts permit one win per chart.'''
    data = vars(ctx).copy()
    st = _init_body_exchange_state(data)
    _queue_body_exchange_options(data, st)
    return _run_body_exchange_trials(data, st)


def _exchange_chart_screen_bucket(chart):
    """Keep an intentional scope exclusion separate from invalid chart input."""
    skip = chart.get('skip')
    if skip == 'outside joint release regions':
        return 'outside_joint_release_regions'
    if skip == 'mixed hair or invalid rest':
        return 'invalid_rest_or_mixed_hair'
    if skip is not None:
        return 'other_prescreen_skip'
    return 'with_candidates' if chart['options'] else 'with_gap_no_candidate'


def _body_exchange_summary(row, budget, chart_total, too_small):
    """Account separately for charts screened and shortlisted options budgeted."""
    chart_screen = dict(total=chart_total, too_small=too_small,
                        no_paid_internal_gap=chart_total-too_small-len(row['charts']),
                        invalid_rest_or_mixed_hair=0, with_gap_no_candidate=0, with_candidates=0)
    fields = ('queued', 'attempted', 'accepted', 'rejected', 'untried_after_win', 'untried_budget')
    by_region = {}
    for chart in row['charts']:
        bucket = _exchange_chart_screen_bucket(chart)
        chart_screen[bucket] = chart_screen.get(bucket, 0) + 1
        counts = by_region.setdefault(chart['region'], dict.fromkeys(fields, 0))
        tests = chart['tests']
        attempted = len(tests)
        accepted = sum(test['reason'] == 'accepted' for test in tests)
        queued = chart['options']
        counts['queued'] += queued
        counts['attempted'] += attempted
        counts['accepted'] += accepted
        counts['rejected'] += attempted - accepted
        # A chart that won cannot use another option, even if the loop stopped first.
        counts['untried_after_win' if accepted else 'untried_budget'] += queued - attempted
    totals = {field: sum(counts[field] for counts in by_region.values()) for field in fields}
    return dict(totals, budget=budget, chart_screen=chart_screen, by_region=by_region)
