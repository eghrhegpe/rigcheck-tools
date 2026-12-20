# -*- coding: utf-8 -*-
"""uv_island_merge.py — merge 主流程状态、轮次选择、接受与打包收尾。"""
from tools.uv import uv_params as _uv_params
from tools.uv.uv_island_base import (
    area,
    chain,
    combinations,
    defaultdict,
    detail_regions,
    direction_fit,
    edge_fit,
    groups,
    joined_mesh,
    np,
    pair_details,
    panels,
    patched_attr,
    plan,
    recuts,
    region_links,
    retry,
    skirt_bridges,
    sleeve_fit,
    winding_ok,
)
from tools.uv.uv_island_body import BodyExchangeContext, body_exchange
from tools.uv.uv_island_arap import multi_arap
from tools.uv.uv_island_slitcap import (
    ElasticCapContext,
    TrimSlitsContext,
    cap_fit,
    cap_links,
    cap_scope_regions,
    elastic_cap_fit,
    protect_strand,
    replan_cap,
    shoe_shells,
    shorten_longest,
    strand_faces,
    stretch_ok,
    trim_slits,
)
from tools.uv.uv_island_unwrap import replan_face, unwrap_hands, unwrap_legs, unwrap_silhouette, unwrap_torso


_MERGE_DEFAULTS = {
    "recut": False, "group_size": 2, "small_first": False, "scope": "body",
    "edge_only": False, "pair_nonmanifold": False, "long_first": False,
    "slit_rounds": 0, "boundary_weld": False, "delta": None, "tail_only": False,
    "local_slit": False, "arap": False, "multi": 0, "strand_seed": None,
    "protect_crown": False, "face_seed": None, "forward_cluster": False,
    "relocate": 0, "elastic": False, "depth": 0, "init": None,
    "candidate_id": None, "joint_release": False, "body_exchange_summary": False,
}
normalize_merge_params = _uv_params.make_param_normalizer(
    _MERGE_DEFAULTS, "merge")


def _prepare_merge_state(ctx):
    """构建 merge 的 labels、区域、邻接、成员表与初始 layout。"""
    v = ctx['v']; f = ctx['f']; ft = ctx['ft']; uv = ctx['uv']
    scope = ctx['scope']; multi = ctx['multi']; pair_nonmanifold = ctx['pair_nonmanifold']
    slit_rounds = ctx['slit_rounds']; boundary_weld = ctx['boundary_weld']
    long_first = ctx['long_first']; strand_seed = ctx['strand_seed']
    edges, adjacent = panels.metrics.build_edges(f)
    if multi or pair_nonmanifold or slit_rounds or boundary_weld or scope in ('skirt', 'footwear', 'hands', 'legs', 'torso', 'cap', 'crown', 'face'):
        # Preserve existing joins on multi-face edges when processing a saved atlas.
        roots, _ = panels.metrics.up.uv_topo_face_labels(
            (f + 1).tolist(), (ft + 1).tolist(), uv.tolist(), len(v))
        # Match chart_id's first-face ordering for deterministic bridge selection.
        order = {root: i for i, root in enumerate(dict.fromkeys(roots))}
        labels = np.asarray([order[root] for root in roots], dtype=int)
    else:
        labels = panels.metrics.chart_id(f, ft, uv, edges, adjacent)
    parts, links = panels.adjacency(v, f)
    locked = parts == 'sleeve'
    regions = plan.discover(v, f)
    growth = {}
    for ids in regions.values():
        locked[ids] = True
    if scope in ('cap', 'crown'):
        if strand_seed is not None:
            ids = strand_faces(f, strand_seed)
            if np.isin(labels, labels[ids]).sum() != len(ids):
                raise ValueError('strand shares a chart with another component')
            regions = {'cap': ids}
        else:
            regions = cap_scope_regions(regions, len(f))
    if scope == 'body':
        protected = set(labels[locked])
        links = [(a, b, s) for a, b, s in links if labels[a] != labels[b]
                 and labels[a] not in protected and labels[b] not in protected]
        owner = None
    else:
        if scope in ('hair', 'cap'):
            for ids in regions.values():
                field = plan.cut.hair.field(v, f, ids)
                growth.update({i: field[i] for i in ids})
        elif scope == 'skirt':
            regions = {'skirt': np.flatnonzero((parts == 'skirt') & ~locked)}
        elif scope in ('details', 'footwear', 'hands', 'legs', 'torso'):
            regions = patched_attr("tools.uv.uv_island_coarsen", "detail_regions", detail_regions)(v, f, adjacent, parts, locked)
        elif scope == 'sleeve':
            z = v[f, 2].mean(axis=1)
            regions = {side: np.flatnonzero((parts == 'sleeve') & (side*z > 0)) for side in (-1, 1)}
        links, owner = region_links(labels, links, regions)
    edge_of = {tuple(sorted(pair)): edge for pair, edge in zip(adjacent, edges) if len(pair) == 2}
    members = defaultdict(list)
    for i, label in enumerate(labels):
        members[int(label)].append(i)
    next_id = len(members)
    layout = uv[ft].copy()
    weights = panels.metrics.face_areas3(v, f)
    if scope == 'cap':
        links = list(cap_links(v, f, links, edge_of, growth))
    elif long_first:
        links = [(i, j, np.linalg.norm(v[a] - v[b])) for i, j, _ in links
                 for a, b in [edge_of[tuple(sorted((i, j)))]]]
    ctx.update(edges=edges, adjacent=adjacent, labels=labels, parts=parts, locked=locked,
               regions=regions, growth=growth, links=links, owner=owner, edge_of=edge_of,
               members=members, next_id=next_id, layout=layout, weights=weights, history=[])


def _replan_merge_scope(ctx):
    """处理 face/crown/footwear/hands/torso/legs 的独立重展开；crown 保护失败时返回最终结果。"""
    v = ctx['v']; f = ctx['f']; ft = ctx['ft']; uv = ctx['uv']
    work = ctx['work']; blender = ctx['blender']; limit = ctx['limit']
    scope = ctx['scope']; labels = ctx['labels']; layout = ctx['layout']
    weights = ctx['weights']; edges = ctx['edges']; adjacent = ctx['adjacent']
    locked = ctx['locked']; regions = ctx['regions']; history = ctx['history']
    next_id = ctx['next_id']; rounds = ctx['rounds']
    if scope == 'face':
        shell = strand_faces(f, ctx['face_seed'])
        ids = shell[weights[shell] > 0]
        if locked[shell].any() or np.intersect1d(labels[shell], labels[np.setdiff1d(np.arange(len(f)), shell)]).size:
            raise ValueError('face shell intersects protected or shared charts')
        history.append(replan_face(v, f, ids, layout, work, blender, limit))
        labels[ids] = next_id
        rounds = 0
    if scope == 'crown':
        ids = regions['cap']
        history.append(replan_cap(v, f, ids, layout, work, blender, limit,
                                  ctx['protect_crown'], ctx['forward_cluster']))
        if ctx['strand_seed'] is not None:
            history[-1]['protection'] = protect_strand(v, f, ids, uv[ft], layout, limit)
        if history[-1]['accepted']:
            labels[ids] = next_id
        elif ctx['protect_crown']:
            return uv[ft].copy(), history
        rounds = 0
    if scope == 'footwear':
        ids = regions.get('footwear', np.empty(0, dtype=int))
        main = shoe_shells(v, f, ids, adjacent)
        if np.intersect1d(labels[main], labels[np.setdiff1d(np.arange(len(f)), main)]).size:
            raise ValueError('shoe shell shares a chart with accessories')
        row = unwrap_silhouette(v, f, main, layout, weights, work, blender, limit, axis=2)
        labels[main[weights[main] > 0]] = next_id
        # Allow folds up to 135 degrees on shoe accessories only.
        details = np.setdiff1d(ids, main)
        row['fold_pairs'] = pair_details(v, f, layout, labels, edges, adjacent,
                                         {'footwear': details}, limit, min_dot=-np.sqrt(.5))
        history.append(row)
        rounds = 0
    if scope == 'hands':
        ids = regions.get('hands', np.empty(0, dtype=int))
        history.append(unwrap_hands(v, f, ids, layout, weights, work, blender, limit))
        labels[ids[weights[ids] > 0]] = next_id
        rounds = 0
    if scope == 'torso':
        ids = np.flatnonzero((ctx['parts'] == 'torso') & ~locked)
        history.append(unwrap_torso(v, f, ids, layout, weights, work, blender, limit))
        labels[ids[weights[ids] > 0]] = next_id
        rounds = 0
    if scope == 'legs':
        ids = regions.get('lower_body', [])
        history.append(unwrap_legs(v, f, ids, layout, weights, work, blender, limit))
        labels[ids] = next_id
        rounds = 0
    ctx['rounds'] = rounds
    return None


def _merge_round_pairs(ctx):
    """按 recut/matching 规则选出本轮待评估岛对，并返回边打分缓存。"""
    labels = ctx['labels']; links = ctx['links']; recut = ctx['recut']
    edge_of = ctx['edge_of']; group_size = ctx['group_size']; blocked = ctx['blocked']
    members = ctx['members']; small_first = ctx['small_first']
    best = {}
    options = defaultdict(list)
    for i, j, score in links:
        pair = tuple(sorted((labels[i], labels[j])))
        if recut and pair[0] != pair[1]:
            options[pair].append((score, edge_of[tuple(sorted((i, j)))]))
        if pair not in best or best[pair][0] < score:
            best[pair] = score, edge_of[tuple(sorted((i, j)))]
    pairs = list(groups(options, group_size, blocked, members if small_first else None) if group_size > 2
                 else panels.matching(labels, links, blocked))
    return best, options, pairs


def _merge_round_batch(ctx, best, options, pairs):
    """把本轮候选对展开为去重后的 joined/recut 候选网格与任务列表。"""
    v = ctx['v']; f = ctx['f']; layout = ctx['layout']; labels = ctx['labels']
    scope = ctx['scope']; recut = ctx['recut']; group_size = ctx['group_size']
    edge_only = ctx['edge_only']; long_first = ctx['long_first']; boundary_weld = ctx['boundary_weld']
    members = ctx['members']; blocked = ctx['blocked']
    points, meshes, jobs = [], [], []
    fits = []
    offset = 0
    for pair in pairs:
        ids = list(chain.from_iterable(members[k] for k in pair))
        if recut:
            borders = [sorted(options[p], key=lambda x: -x[0])
                       for p in combinations(pair, 2) if p in options]
            count = 12 if scope == 'details' and len(ids) < 250 else 4
            bridges = [e for _, e in borders[0][:count]] if group_size == 2 else [
                set(chain.from_iterable(rows[i % len(rows)][1] for rows in borders))
                for i in range(min(4, max(map(len, borders))))]
            if long_first:
                # Try the full common boundary before individual seed edges.
                bridges.insert(0, set(chain.from_iterable(e for _, e in borders[0])))
            if edge_only:
                blocked.add(pair)
                for edge in bridges:
                    fit = edge_fit(f[ids], layout[ids], len(members[pair[0]]), edge)
                    if fit is not None:
                        fits.append(fit)
                        jobs.append((pair, None, ids, True))
                continue
            if scope == 'skirt':
                left, right = (members[k] for k in pair)
                if boundary_weld:
                    bridges = skirt_bridges(borders[0])
                candidates = (joined_mesh(f, layout, left, right, bridge) for bridge in bridges)
            else:
                candidates = recuts(v, f[ids], layout[ids], bridges, boundary_weld)
        else:
            left, right = (members[k] for k in pair)
            candidates = (joined_mesh(f, layout, left, right, bridge)
                          for bridge in (None, best[pair][1]))
        seen = set()
        for index, (vertices, mesh) in enumerate(candidates):
            key = np.unique(mesh, return_index=True, return_inverse=True)
            signature = key[1][key[2]].tobytes()
            if signature in seen:
                continue
            seen.add(signature)
            points.append(v[vertices])
            meshes.append(mesh + offset)
            offset += len(vertices)
            jobs.append((pair, mesh, ids, not recut and index > 0))
        if not seen:
            blocked.add(pair)
    return dict(points=points, meshes=meshes, jobs=jobs, fits=fits, pair_count=len(pairs))


def _merge_round_trials(ctx, batch):
    """运行本轮候选的 Blender/edge_only 展开并返回拼接后的 trials。"""
    if ctx['edge_only']:
        return np.concatenate(batch['fits'])
    work = ctx['work']; scope = ctx['scope']
    src, dst = work / 'batch.npz', work / 'batch.npy'
    np.savez(src, verts=np.concatenate(batch['points']), faces=np.concatenate(batch['meshes']))
    script = panels.SCRIPT
    if scope == 'skirt':
        script = script.replace("method='ANGLE_BASED'", "method='MINIMUM_STRETCH'")
    if scope == 'details':
        script = script.replace("method='ANGLE_BASED'", "method='CONFORMAL'")
    plan.uv_regen.blender_script(script, [str(src), str(dst), 'join'], ctx['blender'])
    return np.load(dst).astype(float)


def _merge_accept_round(ctx, batch, trials):
    """逐 trial 做连续/可接受/绕向/方向校验，接受则写回 layout/labels/members 并返回统计行。"""
    v = ctx['v']; f = ctx['f']; layout = ctx['layout']; labels = ctx['labels']
    weights = ctx['weights']; limit = ctx['limit']; delta = ctx['delta']
    scope = ctx['scope']; members = ctx['members']; blocked = ctx['blocked']
    growth = ctx['growth']; elastic = ctx['elastic']; next_id = ctx['next_id']
    offset = 0
    accepted = partial = rejected = discontinuous = unacceptable = 0
    direction_rejected = relaxed_count = attempts = 0
    for pair, mesh, ids, single in batch['jobs']:
        trial = trials[offset:offset + len(ids)]
        offset += len(ids)
        if pair[0] not in members:
            continue
        if mesh is not None and not panels.continuous(mesh, trial):
            discontinuous += 1
            blocked.add(pair)
            continue
        if not panels.acceptable(weights[ids], trial, limit) or (
                delta is not None and not stretch_ok(weights[ids], layout[ids], trial, labels[ids], delta)):
            unacceptable += 1
            blocked.add(pair)
            continue
        if not winding_ok(v, f[ids], trial):
            rejected += 1
            blocked.add(pair)
            continue
        if scope in ('hair', 'cap'):
            try:
                previous = plan.cut.hair.stats(*plan.cut.hair.angles(v, f, ids, layout, growth)[1:])
                if scope == 'cap':
                    trial, stats = cap_fit(v, f, ids, trial, growth, previous)
                    if elastic:
                        attempts += 1
                        trial, stats, changed = elastic_cap_fit(ElasticCapContext(
                            v, f, ids, layout[ids], trial, growth, previous, weights[ids],
                            limit, delta, labels[ids]))
                        relaxed_count += int(changed)
                else:
                    trial, stats = direction_fit(v, f, ids, trial, growth)
            except ValueError:
                blocked.add(pair)
                direction_rejected += 1
                continue
            if any(stats[k] > previous[k] + 1e-10 for k in ('error_deg', 'rev90', 'rev120')):
                blocked.add(pair)
                direction_rejected += 1
                continue
        if scope == 'sleeve':
            trial = patched_attr("tools.uv.uv_island_coarsen", "sleeve_fit", sleeve_fit)(layout[ids], trial, weights[ids])
            if trial is None:
                blocked.add(pair)
                direction_rejected += 1
                continue
        scale = np.sqrt(area(layout[ids]) / area(trial))
        if not np.isfinite(scale) or scale <= 0:
            blocked.add(pair)
            continue
        layout[ids] = (trial - trial.mean((0, 1))) * scale
        for k in pair:
            members.pop(k)
        members[next_id] = ids
        labels[ids] = next_id
        next_id += 1
        accepted += 1
        partial += int(single)
    ctx['next_id'] = next_id
    row = dict(pairs=batch['pair_count'], accepted=accepted, single=partial, rejected_exact=rejected,
               candidates=len(batch['jobs']), discontinuous=discontinuous, unacceptable=unacceptable,
               direction_rejected=direction_rejected)
    if elastic:
        row.update(checked=attempts, relaxed=relaxed_count)
    return row


def _merge_finalize_content(ctx):
    """主合并循环后的 hair/cap 对齐、nonmanifold 统计与 tail/skirt locked 调整。"""
    v = ctx['v']; f = ctx['f']; layout = ctx['layout']; labels = ctx['labels']
    weights = ctx['weights']; limit = ctx['limit']; delta = ctx['delta']
    scope = ctx['scope']; growth = ctx['growth']; members = ctx['members']
    history = ctx['history']; owner = ctx['owner']; elastic = ctx['elastic']
    if not elastic and scope in ('hair', 'cap'):
        for ids in members.values():
            if owner[ids[0]] < 0:
                continue
            try:
                old = plan.cut.hair.stats(*plan.cut.hair.angles(v, f, ids, layout, growth)[1:])
                if scope == 'cap':
                    aligned, stats = cap_fit(v, f, ids, layout[ids], growth, old)
                else:
                    aligned, stats = direction_fit(v, f, ids, layout[ids], growth)
            except ValueError:
                continue
            if all(stats[k] <= old[k] + 1e-10 for k in ('error_deg', 'rev90', 'rev120')):
                layout[ids] = aligned
    if ctx['pair_nonmanifold']:
        counts = pair_details(v, f, layout, labels, ctx['edges'], ctx['adjacent'],
                              patched_attr("tools.uv.uv_island_coarsen", "detail_regions", detail_regions)(v, f, ctx['adjacent'], ctx['parts'], ctx['locked']), limit)
        history.append(dict(accepted=sum(counts.values()), nonmanifold=counts))
    tail_growth = None
    locked = ctx['locked']
    if scope == 'skirt':
        locked = owner < 0
    if scope == 'cap':
        locked = owner < 0
        tail_growth = growth
    elif ctx['tail_only']:
        tail = plan.discover(v, f)['tail']
        locked = ~np.isin(np.arange(len(f)), tail)
        tail_growth = plan.cut.hair.field(v, f, tail)
    ctx.update(locked=locked, tail_growth=tail_growth)


def _merge_optional_stages(ctx):
    """执行 body_exchange/multi_arap/local_slit 与 slit 修短后处理。"""
    v = ctx['v']; f = ctx['f']; layout = ctx['layout']; labels = ctx['labels']
    weights = ctx['weights']; edges = ctx['edges']; adjacent = ctx['adjacent']
    regions = ctx['regions']; parts = ctx['parts']; limit = ctx['limit']; delta = ctx['delta']
    history = ctx['history']; locked = ctx['locked']; tail_growth = ctx['tail_growth']
    init = ctx['init']; relocate = ctx['relocate']; multi = ctx['multi']
    if init in ('body-exchange', 'garment-flow'):
        history.append(body_exchange(BodyExchangeContext(
            v, f, layout, labels, weights, edges, adjacent, regions, parts, limit, delta, relocate,
            init == 'garment-flow', release=ctx['joint_release'],
            budget_summary=ctx['body_exchange_summary'])))
    elif multi:
        history.append(multi_arap(v, f, layout, labels, weights, edges, adjacent, regions,
                                  limit=limit, delta=delta, steps=multi, relocate=relocate,
                                  depth=ctx['depth'], init=init, candidate_id=ctx['candidate_id']))
    if ctx['local_slit']:
        history.append(shorten_longest(v, f, layout, labels, ~locked, weights, limit, delta, ctx['arap']))
    for _ in range(ctx['slit_rounds']):
        row = trim_slits(TrimSlitsContext(
            v, f, layout, labels, locked, weights, ctx['work'], ctx['blender'],
            limit, delta=delta, growth=tail_growth, cap=ctx['scope'] == 'cap'))
        history.append(row)
        print(row, flush=True)
        if not row['accepted']:
            break


def _merge_pack_result(ctx):
    """按是否需要 split-seam 重打包生成最终 packed 与 history。"""
    v = ctx['v']; f = ctx['f']; layout = ctx['layout']; labels = ctx['labels']
    work = ctx['work']; blender = ctx['blender']; history = ctx['history']
    scope = ctx['scope']; multi = ctx['multi']; pair_nonmanifold = ctx['pair_nonmanifold']
    slit_rounds = ctx['slit_rounds']; boundary_weld = ctx['boundary_weld']
    if multi or pair_nonmanifold or slit_rounds or boundary_weld or scope in ('skirt', 'footwear', 'hands', 'legs', 'torso', 'cap', 'crown', 'face'):
        # Split only the temporary packing mesh along UV discontinuities.
        keys = np.column_stack((np.repeat(labels, 3), f.ravel(), layout.reshape(-1, 2)))
        unique, inverse = np.unique(keys, axis=0, return_inverse=True)
        return plan.cut.pack(v[unique[:, 1].astype(int)], inverse.reshape(-1, 3),
                             layout, work, blender), history
    keys = np.column_stack((np.repeat(labels, 3), layout.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    pts, tex, mesh, corners, _ = retry.legal.split_charts_to_seams(
        v, unique[:, 1:], f, inverse.reshape(-1, 3), list(ctx['members'].values()))
    return plan.cut.pack(pts, mesh.astype(int), tex[corners.astype(int)], work, blender), history


def merge(v, f, ft, uv, work, blender, rounds, limit, params=None, **overrides):
    """合并相邻 UV 岛；可选配置通过 params 映射/关键字覆盖，由 normalize_merge_params 校验。"""
    ctx = dict(v=v, f=f, ft=ft, uv=uv, work=work, blender=blender, rounds=rounds, limit=limit)
    ctx.update(normalize_merge_params(params, **overrides))
    _prepare_merge_state(ctx)
    early = _replan_merge_scope(ctx)
    if early is not None:
        return early
    ctx['blocked'] = set()
    for step in range(ctx['rounds']):
        best, options, pairs = _merge_round_pairs(ctx)
        if not pairs:
            break
        batch = _merge_round_batch(ctx, best, options, pairs)
        if not batch['jobs']:
            continue
        trials = _merge_round_trials(ctx, batch)
        row = _merge_accept_round(ctx, batch, trials)
        ctx['history'].append(row)
        print(step, row, flush=True)
    _merge_finalize_content(ctx)
    _merge_optional_stages(ctx)
    return _merge_pack_result(ctx)
