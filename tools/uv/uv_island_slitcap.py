# -*- coding: utf-8 -*-
"""uv_island_slitcap.py — 细缝、帽片与弹性帽/鞋/手部相关几何辅助。"""
from dataclasses import dataclass
from tools.uv.uv_island_base import (
    area,
    chain,
    direction_fit,
    groups,
    np,
    panels,
    plan,
    slit_candidates,
    winding_ok,
)
from tools.uv.uv_island_local import local_weld


def shorten_longest(v, f, layout, labels, eligible, weights, limit, delta, arap=False):
    """Try longest unbranched skirt dart first. Keep rejected steps out of the atlas."""
    longest = 0
    for label in np.unique(labels[eligible]):
        ids = np.flatnonzero(labels == label)
        if not eligible[ids].all() or np.any(weights[ids] <= 0):
            continue
        for path in slit_candidates(f[ids], layout[ids], paths_only=True):
            if len(path) > longest:
                longest, target, chain = len(path), ids, path
    row = dict(accepted=0, path_edges=longest, trials=[])
    if not longest:
        return row
    old = layout[target]
    keys = np.column_stack((f[target].ravel(), old.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    for n in dict.fromkeys(min(size, longest) for size in (longest, 64, 48, 40, 32, 28, 24, 20, 16, 12, 8, 4, 2, 1)):
        remap = np.arange(len(unique))
        for x, y in chain[:n]:
            remap[y] = x
        _, mesh = np.unique(remap[inverse], return_inverse=True)
        for radius in ((48, 32, 16) if arap else (24, 8)):
            trial = local_weld(mesh.reshape(-1, 3), old, rings=radius, arap=arap)
            reason = 'accepted'
            if not panels.acceptable(weights[target], trial, limit):
                reason = 'area or overlap'
            elif delta is not None and not stretch_ok(weights[target], old, trial, labels[target], delta):
                reason = 'stretch delta'
            elif not winding_ok(v, f[target], trial):
                reason = 'winding'
            row['trials'].append(dict(edges=n, rings=radius, result=reason))
            if reason == 'accepted':
                if arap:
                    jac = np.linalg.inv(old[:, 1:]-old[:, :1]) @ (trial[:, 1:]-trial[:, :1])
                    sv = np.linalg.svd(jac, compute_uv=False)
                    row['relative_anisotropy_p95_p99_max'] = np.percentile(sv[:, 0]/sv[:, 1], [95, 99, 100]).tolist()
                layout[target] = trial
                row.update(accepted=1, welded=n, faces=len(target))
                return row
    return row


def relax_slit(mesh, old, bias):
    """Spread the welded corner displacement locally, penalizing distant motion."""
    from scipy.sparse import coo_matrix, diags
    from scipy.sparse.linalg import spsolve
    corners = old.reshape(-1, 2)
    _, first, inverse = np.unique(corners, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.reshape(mesh.shape)
    p = corners[first]
    group = mesh.ravel()[first]
    count = np.bincount(group)
    fixed = count[group] > 1
    if not fixed.any() or fixed.all() or not np.array_equal(group[inverse], mesh):
        return
    avg = np.column_stack([np.bincount(group, x) for x in p.T]) / np.maximum(count[:, None], 1)
    for j in np.unique(group[fixed]):
        pair = p[group == j]
        if len(pair) == 2:
            avg[j] = pair[0] * bias + pair[1] * (1 - bias)
    displacement = avg[group] - p
    i, j = inverse.ravel(), np.roll(inverse, 1, axis=1).ravel()
    graph = coo_matrix((np.ones(len(i)), (i, j)), shape=(len(p), len(p))).tocsr()
    graph = graph + graph.T
    degree = np.asarray(graph.sum(axis=1)).ravel()
    free = ~fixed
    for strength in (0.02, 0.2, 1.0):
        matrix = diags(degree * (1 + strength)) - graph
        displacement[free] = spsolve(matrix[free][:, free], graph[free][:, fixed] @ displacement[fixed])
        moved = p + displacement
        moved[fixed] = avg[group[fixed]]
        yield moved[inverse]


def slit_trials(jobs, trials, layout, local):
    offset = 0
    for label, ids, mesh, depth in jobs:
        yield label, ids, mesh, depth, trials[offset:offset + len(ids)]
        offset += len(ids)
        if local:
            old = layout[ids]
            for bias in (.9, .1, .75, .25, .5):
                for trial in relax_slit(mesh, old, bias):
                    yield label, ids, mesh, depth, trial


def stretch_ok(weights, old, trial, labels, delta):
    """Compare pooled percentiles after normalizing each original chart independently."""
    def ratios(w, q):
        r = w / np.abs(np.linalg.det(q[:, 1:] - q[:, :1]))
        r /= np.median(r)
        return np.maximum(r, 1 / r)
    before = np.concatenate([ratios(weights[labels == k], old[labels == k]) for k in np.unique(labels)])
    return np.all(np.percentile(ratios(weights, trial), [95, 99]) <=
                  np.percentile(before, [95, 99]) + delta + 1e-10)


@dataclass
class TrimSlitsContext:
    """Mesh/layout state and options for trim_slits."""
    v: object
    f: object
    layout: object
    labels: object
    locked: object
    weights: object
    work: object
    blender: object
    limit: object
    delta: object = None
    growth: object = None
    cap: bool = False


def trim_slits(ctx):
    v, f, layout, labels, locked, weights, work, blender, limit = (
        ctx.v, ctx.f, ctx.layout, ctx.labels, ctx.locked, ctx.weights, ctx.work,
        ctx.blender, ctx.limit)
    delta, growth, cap = ctx.delta, ctx.growth, ctx.cap
    jobs, points, meshes = [], [], []
    offset = 0
    for label in np.unique(labels):
        ids = np.flatnonzero(labels == label)
        if locked[ids].any() or len(ids) < 3:
            continue
        for vertices, mesh, depth in slit_candidates(f[ids], layout[ids]):
            jobs.append((int(label), ids, mesh, depth))
            points.append(v[vertices])
            meshes.append(mesh + offset)
            offset += len(vertices)
    accepted = {}
    if jobs:
        src, dst = work / 'slits.npz', work / 'slits.npy'
        np.savez(src, verts=np.concatenate(points), faces=np.concatenate(meshes))
        plan.uv_regen.blender_script(panels.SCRIPT, [str(src), str(dst), 'join'], blender)
        trials = np.load(dst).astype(float)
        for label, ids, mesh, depth, trial in slit_trials(jobs, trials, layout, growth is not None):
            if label in accepted or not panels.continuous(mesh, trial):
                continue
            if panels.acceptable(weights[ids], trial, limit) and winding_ok(v, f[ids], trial):
                if delta is not None and not stretch_ok(weights[ids], layout[ids], trial, labels[ids], delta):
                    continue
                if growth is not None:
                    try:
                        old = plan.cut.hair.stats(*plan.cut.hair.angles(v, f, ids, layout, growth)[1:])
                        if cap:
                            trial, stats = cap_fit(v, f, ids, trial, growth, old)
                        else:
                            trial, stats = direction_fit(v, f, ids, trial, growth)
                    except ValueError:
                        continue
                    if any(stats[k] > old[k] + 1e-10 for k in ('error_deg', 'rev90', 'rev120')):
                        continue
                scale = np.sqrt(area(layout[ids]) / area(trial))
                layout[ids] = (trial - trial.mean((0, 1))) * scale
                accepted[label] = depth
    return dict(accepted=len(accepted), candidates=len(jobs), slit_steps=sum(accepted.values()))


def manifold_fans(faces):
    """Split only temporary UV vertices, joining corners across two-face edges."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    edges, adjacent = panels.metrics.build_edges(faces)
    pairs = [(3*i + list(faces[i]).index(x), 3*j + list(faces[j]).index(x))
             for edge, pair in zip(edges, adjacent) if len(pair) == 2
             for i, j in [pair] for x in edge]
    i, j = np.asarray(pairs, int).reshape(-1, 2).T
    graph = coo_matrix((np.ones(len(i)), (i, j)), shape=(faces.size,)*2)
    _, labels = connected_components(graph, directed=False)
    used = faces.ravel()[np.unique(labels, return_index=True)[1]]
    return used, labels.reshape(-1, 3)


def cap_borders(q, edges, adjacent, tri, labels):
    for edge, pair in zip(edges, adjacent):
        if len(pair) != 2:
            continue
        i, j = pair
        if labels[i] != labels[j] or any(
                not np.array_equal(tri[i, list(q[i]).index(x)], tri[j, list(q[j]).index(x)])
                for x in edge):
            yield tuple(edge)


def protect_strand(v, f, ids, original, layout, limit, isolated=()):
    """Retain forward samples. Try continuous relaxation before splitting reversed tips."""
    hair = plan.cut.hair
    field = hair.field(v, f, ids)
    samples, before, _ = hair.angles(v, f, ids, original, field)
    current, radians, weights = hair.angles(v, f, ids, layout, field)
    if not np.array_equal(samples,current):
        raise ValueError('strand samples changed')
    forward = abs(before) <= np.pi/2
    bad = forward & (abs(radians)>np.pi/2)
    if not bad.any():
        return dict(new_reversals=0)
    tri = layout[ids].copy()
    world = panels.metrics.face_areas3(v,f[ids])
    order = np.searchsorted(ids,samples)
    baseline = hair.stats(before,weights)
    for cutoff in (180,160,150,140,120,100,90):
        split = bad & (abs(radians)>np.deg2rad(cutoff))
        rest = tri.copy()
        rest[order[split]] = 2*tri.max()+1-rest[order[split]]
        _, index = np.unique(rest.reshape(-1,2),axis=0,return_inverse=True)
        growth = np.zeros((len(ids),2))
        growth[order[forward]] = np.stack((np.sin(radians[forward]),-np.cos(radians[forward])),1)
        growth[order[split]] *= -1
        trial = local_weld(index.reshape(-1,3),rest,rings=6,arap=True,growth_uv=growth)
        active = np.setdiff1d(np.arange(len(ids)), isolated)
        if (not panels.acceptable(world,trial,limit) or not winding_ok(v,f[ids[active]],trial[active])
                or any(not winding_ok(v,f[ids[[i]]],trial[[i]]) for i in isolated)):
            continue
        candidate = layout.copy()
        candidate[ids] = trial
        check, angles, _ = hair.angles(v,f,ids,candidate,field)
        if not np.array_equal(samples,check) or np.any(forward & (abs(angles)>np.pi/2)):
            continue
        stats = hair.stats(angles,weights)
        if any(stats[key]>baseline[key] for key in ('rev90','rev120','error_deg')):
            continue
        layout[ids] = (trial-trial.mean((0,1)))*np.sqrt(area(tri)/area(trial))
        return dict(initial_reversals=int(bad.sum()),new_reversals=0,split_faces=samples[split].tolist(),stats=stats)
    raise ValueError('no strand candidate preserves forward samples')


def cap_scope_regions(regions, count):
    """Crown and cap scopes need a hair region; a standalone part patch is entirely hair."""
    if 'cap' in regions:
        return {'cap': regions['cap']}
    if not regions:
        return {'cap': np.arange(count)}
    raise ValueError('no crown region in this atlas; pass --strand-seed for one shell')


def area_check(weights, triangles, limit):
    """Accept the faces that can actually carry texel information.

    A zero-area 3D triangle has no world/UV ratio to fail, yet rejection_reason()
    reports the whole region as orientation_or_zero_area when any is present. The
    relabel paths already skip those faces, so the area gate does the same here.
    """
    keep = weights > 0
    return bool(keep.any()) and panels.acceptable(weights[keep], triangles[keep], limit)


def strand_faces(f, seed):
    """Select an isolated two-face-connected strand by zero-based seed triangle."""
    if not 0 <= seed < len(f):
        raise ValueError("strand seed outside mesh")
    adj = panels.metrics.build_edges(f)[1]
    shell = np.asarray(panels.components(len(f), [p for p in adj if len(p)==2])[0])
    return np.flatnonzero(shell == shell[seed])


class NoCandidate(ValueError):
    """Every re-unwrap candidate failed; carry the ledger so the report can keep it."""

    def __init__(self, scope, rows):
        super().__init__(f'no valid {scope} candidate: ' + str(rows))
        self.scope = scope
        self.rows = rows


def replan_cap(v, f, ids, layout, work, blender, limit, protect=False, forward_cluster=False):
    cut = plan.cut
    used, q = manifold_fans(f[ids])
    p = v[used]
    domain = np.arange(len(q))
    field = cut.hair.field(v, f, ids)
    growth = {i: field[j] for i, j in enumerate(ids)}
    old = cut.hair.stats(*cut.hair.angles(v, f, ids, layout, field)[1:])
    edges, adjacent = panels.metrics.build_edges(q)
    weights = panels.metrics.face_areas3(p, q)
    unit = 1000. if np.abs(v).max() < 10 else 1.
    vis = panels.metrics.visible_faces(v[:, [2, 1, 0]] * [-unit, unit, unit], f)[0][ids]
    exposed = {tuple(e) for e, pair in zip(edges, adjacent) if len(pair) == 2 and vis[pair].all()}
    best = None
    rows = []
    path = work / 'crown.obj'
    configs = ((.08, 1., 2.), (.04, 1., 7.), (.12, .5, 12.))
    forward = None
    if forward_cluster:
        samples, angles, _ = cut.hair.angles(v, f, ids, layout, field)
        forward = np.isin(ids, samples[abs(angles) <= np.pi/2])
    elif protect:
        configs = ((.10, .5, 10.), (.12, 1., 16.), (.14, .75, 8.))
    for fraction, bias, crease in configs:
        dist, flow, *_ = cut.hair.direction.build_growth_field(
            p, q, domain, top_frac=fraction*np.ptp(p[:, 1]))
        guides = cut.longitudinal(p, q, dist, flow, bias=bias, crease=crease)
        cut.seam.run_blender_lscm_unwrap(p, q, guides, str(path), method='MINIMUM_STRETCH',
                                         blender=blender, pack=False)
        points, mesh, ix, uv = panels.metrics.load_obj(path)
        if not np.array_equal(q, mesh) or not np.allclose(points, p, atol=5.1e-7, rtol=0):
            raise ValueError('crown unwrap changed geometry')
        tri = uv[ix]
        isolated = np.flatnonzero(np.linalg.det(tri[:, 1:] - tri[:, :1]) <= 0)
        active = np.setdiff1d(domain, isolated)
        if not len(active):
            continue
        for strength in (16, 19, 22):
            row = dict(fraction=fraction, bias=bias, crease=crease, strength=strength,
                       guides=len(guides), isolated=isolated.tolist())
            rows.append(row)
            labels, _ = cut.cluster(p, q, tri, growth, strength)
            labels[isolated] = len(q) + isolated
            cuts = list(cap_borders(q, edges, adjacent, tri, labels))
            try:
                trial = cut.unfold(p, q, cuts, blender, path)
            except ValueError as exc:
                row['reject'] = str(exc)
                continue
            groups, _ = cut.cluster(p, q, trial, growth, 1, forward=forward)
            aligned, stats = cut.align(p, q, trial, groups, growth, forward=forward)
            if protect:
                candidate = layout.copy()
                candidate[ids] = aligned
                try:
                    row['protection'] = protect_strand(v,f,ids,layout,candidate,limit,isolated)
                except ValueError as exc:
                    row['reject'] = str(exc)
                    continue
                aligned = candidate[ids]
                stats = cut.hair.stats(*cut.hair.angles(v,f,ids,candidate,field)[1:])
                coords, lookup = np.unique(aligned.reshape(-1,2),axis=0,return_inverse=True)
                groups = panels.metrics.chart_id(q,lookup.reshape(-1,3),coords,edges,adjacent)
            row.update(stats)
            if any(stats[key] > old[key] for key in ('error_deg', 'rev90', 'rev120')):
                row['reject'] = 'direction'
                continue
            if not area_check(weights, aligned, limit):
                row['reject'] = 'stretch or overlap'
                continue
            # Every isolated seed face must become its own valid, positive UV island.
            if (not winding_ok(v, f[ids[active]], aligned[active]) or any(
                    np.count_nonzero(groups == groups[i]) != 1 or
                    not winding_ok(p, q[[i]], aligned[[i]]) for i in isolated)):
                row['reject'] = 'winding'
                continue
            borders = list(cap_borders(q, edges, adjacent, aligned, groups))
            lengths = {e: float(unit*np.linalg.norm(p[e[0]]-p[e[1]])) for e in borders}
            length = sum(lengths.values())
            visible = sum(value for e, value in lengths.items() if e in exposed)
            row.update(length_mm=length, visible_mm=visible, islands=len(set(groups)))
            score = length + 2*visible
            if best is None or score < best[0]:
                best = score, len(rows)-1, aligned
    if best is None:
        if protect:
            return dict(accepted=0, candidates=rows, winner=None)
        raise NoCandidate('crown', rows)
    _, winner, aligned = best
    layout[ids] = (aligned-aligned.mean((0, 1))) * np.sqrt(area(layout[ids])/area(aligned))
    return dict(accepted=1, candidates=rows, winner=winner)


def cap_rotation(radians, weights, baseline, initial=None):
    """Search rigid rotations without increasing either reversed-area fraction."""
    angles = np.deg2rad(np.arange(-180, 180))
    diff = np.abs((radians[None, :] + angles[:, None] + np.pi) % (2*np.pi) - np.pi)
    weights = weights / weights.sum()
    feasible = np.ones(len(angles), bool)
    if initial is not None:
        if initial.shape != radians.shape:
            raise ValueError('changed growth samples')
        turns = (radians-initial+np.pi)%(2*np.pi)-np.pi
        feasible &= np.all(abs((turns[None,:]+angles[:,None]+np.pi)%(2*np.pi)-np.pi) <= np.deg2rad(15), axis=1)
        feasible &= np.all(diff[:,abs(initial)<=np.pi/2] <= np.pi/2, axis=1)
    for threshold, key in ((90, 'rev90'), (120, 'rev120')):
        # Keep a small margin at the strict 90/120 degree readback thresholds.
        fraction = ((diff > np.deg2rad(threshold) - 1e-8) * weights).sum(axis=1)
        feasible &= fraction <= baseline[key] + 1e-10
    error = np.sum(diff * weights, axis=1)
    return angles[np.argmin(np.where(feasible, error, np.inf))] if feasible.any() else 0.


def cap_fit(v, f, ids, trial, growth, baseline, initial=None):
    hair = plan.cut.hair
    local = {k: growth[i] for k, i in enumerate(ids)}
    _, radians, weights = hair.angles(v, f[ids], np.arange(len(ids)), trial, local)
    angle = cap_rotation(radians, weights, baseline, initial)
    c, s = np.cos(angle), np.sin(angle)
    return trial @ np.array([[c, s], [-s, c]]), hair.stats(radians + angle, weights)


@dataclass
class ElasticCapContext:
    """Connected cap candidate state for forward-direction relaxation."""
    v: object
    f: object
    ids: object
    old: object
    trial: object
    growth: object
    baseline: object
    weights: object
    limit: object
    delta: object
    labels: object


def elastic_cap_fit(ctx):
    """Relax a connected candidate without splitting tips or reversing forward samples."""
    v, f, ids, old, trial, growth, baseline, weights, limit, delta, labels = (
        ctx.v, ctx.f, ctx.ids, ctx.old, ctx.trial, ctx.growth, ctx.baseline,
        ctx.weights, ctx.limit, ctx.delta, ctx.labels)
    hair = plan.cut.hair
    local = {k: growth[i] for k, i in enumerate(ids)}
    subset = np.arange(len(ids))
    samples, before, _ = hair.angles(v, f[ids], subset, old, local)
    def check(uv):
        indices, angle, w = hair.angles(v, f[ids], subset, uv, local)
        if not np.array_equal(samples, indices):
            raise ValueError('changed growth samples')
        stats = hair.stats(angle, w)
        good = (not np.any((abs(before) <= np.pi/2) & (abs(angle) > np.pi/2))
                and all(stats[k] <= baseline[k]+1e-10 for k in ('error_deg', 'rev90', 'rev120')))
        return good, angle, stats
    good, angle, stats = check(trial)
    if good:
        return trial, stats, False
    flow = np.zeros((len(ids), 2))
    forward = abs(before) <= np.pi/2
    flow[samples[forward]] = np.stack((np.sin(angle[forward]), -np.cos(angle[forward])), axis=1)
    mesh = np.unique(np.column_stack((f[ids].ravel(), trial.reshape(-1, 2))),
                     axis=0, return_inverse=True)[1].reshape(-1, 3)
    if np.any(np.linalg.det(trial[:, 1:] - trial[:, :1]) <= 1e-14):
        raise ValueError('nonpositive rest triangle')
    for strength in (0., .15, .6, 2.):
        relaxed = local_weld(mesh, trial, rings=8, arap=True, growth_uv=flow, straighten=strength)
        if (not area_check(weights, relaxed, limit) or not winding_ok(v, f[ids], relaxed)
                or (delta is not None and not stretch_ok(weights, old, relaxed, labels, delta))):
            continue
        good, _, stats = check(relaxed)
        if good:
            return relaxed, stats, True
    raise ValueError('elastic fit rejected')


def cap_priority(edge, cosine, flow, visible):
    """Prefer closing exposed, smooth and cross-grain edges."""
    length = np.linalg.norm(edge)
    norm = length * np.linalg.norm(flow)
    cross = 1 - abs(edge @ flow) / norm if norm else 0.
    return length * (1 + 4 * visible + max(0., cosine) ** 8 + 2 * cross)


def cap_links(v, f, links, edge_of, growth):
    unit = 1000. if np.abs(v).max() < 10 else 1.
    vis = panels.metrics.visible_faces(v[:, [2, 1, 0]] * [-unit, unit, unit], f)[0]
    a, b, c = v[f].transpose(1, 0, 2)
    normals = np.cross(b-a, c-a)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-20)
    for i, j, _ in links:
        x, y = edge_of[tuple(sorted((i, j)))]
        score = cap_priority(v[x]-v[y], normals[i] @ normals[j],
                             growth[i]+growth[j], bool(vis[i] and vis[j]))
        yield i, j, score


def shoe_shells(v, f, ids, adjacent):
    """Select one elongated, foot-length shell on each side of the sagittal plane."""
    shells = np.asarray(panels.components(len(f), [a for a in adjacent if len(a) == 2])[0])
    mid = (v[:, 2].min() + v[:, 2].max()) / 2
    shoes = {}
    for k in np.unique(shells[ids]):
        group = ids[shells[ids] == k]
        pts = v[f[group]].reshape(-1, 3)
        length, height, width = np.ptp(pts, axis=0)
        if length < .08 * np.ptp(v[:, 1]) or length <= width or height <= 0:
            continue
        if pts[:, 2].min() <= mid <= pts[:, 2].max():
            continue
        side = pts[0, 2] > mid
        if side in shoes:
            raise ValueError('ambiguous shoe shell')
        shoes[side] = group
    if len(shoes) != 2:
        raise ValueError('expected two separate shoe shells')
    return np.sort(np.concatenate(list(shoes.values())))
