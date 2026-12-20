"""Experimental adjacent island re-unwrapping on triangulated Y-up T-pose OBJ."""
import argparse
from itertools import combinations, chain
from collections import defaultdict
from pathlib import Path
import sys
import tempfile
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uv_island_retry as retry
import uv_chart_merge

panels = retry.panels
plan = retry.plan


def skirt_bridges(rows):
    """Grow partial welds from high-priority edges without crossing disconnected hems."""
    yield set(chain.from_iterable(edge for _, edge in rows))
    for _, seed in rows[:4]:
        zone = set(seed)
        stages = [zone.copy()]
        for _ in range(4):
            wider = zone.union(*(edge for _, edge in rows if zone.intersection(edge)))
            if wider == zone:
                break
            stages.append(wider)
            zone = wider
        yield from reversed(stages)


def joined_mesh(f, layout, left, right, bridge=None):
    """Keep existing internal cuts. Weld only specified boundary vertices."""
    ids = left + right
    mesh = f[ids]
    owners = np.repeat([0, 1], [3 * len(left), 3 * len(right)])
    keys = np.column_stack((mesh.ravel(), owners, layout[ids].reshape(-1, 2)))
    if bridge is None:
        shared = np.intersect1d(f[left], f[right])
        keys[np.isin(keys[:, 0], shared), 1:] = 0
    else:
        for vertex in bridge:
            keys[keys[:, 0] == vertex, 1:] = 0
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    return unique[:, 0].astype(int), inverse.reshape(-1, 3)


def area(t):
    return np.abs(np.linalg.det(t[:, 1:] - t[:, :1])).sum()


def winding_ok(v, faces, trial):
    uv, ft = np.unique(trial.reshape(-1, 2), axis=0, return_inverse=True)
    result = retry.audit.audit_faces(v, uv, faces, ft.reshape(-1, 3), include_pairs=False)
    return retry.legal.exact_legal(result)


def recuts(v, faces, layout, bridges, weld=False):
    """Reconnect face corners around the interface, retaining a connected dual tree."""
    edges, adjacent = panels.metrics.build_edges(faces)
    rows = []
    old = 0.
    for edge, pair in zip(edges, adjacent):
        if len(pair) != 2:
            continue
        i, j = pair
        corners = [(3*i + list(faces[i]).index(x), 3*j + list(faces[j]).index(x)) for x in edge]
        length = np.linalg.norm(v[edge[0]] - v[edge[1]])
        cut = any(not np.array_equal(layout.reshape(-1, 2)[a], layout.reshape(-1, 2)[b])
                  for a, b in corners)
        old += length * cut
        rows.append((length, i, j, corners, set(edge), cut))
    rows.sort(key=lambda row: -row[0])
    def root(parent, x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for bridge in bridges:
        zone = set(bridge)
        for mode in (('weld', 'swap', 'open') if weld else ('swap', 'open')):
            dual = list(range(len(faces)))
            parent = list(range(faces.size))
            for length, i, j, corners, edge, cut in rows:
                local = edge <= zone if mode == 'weld' else not zone.isdisjoint(edge)
                if cut and not local:
                    continue
                a, b = root(dual, i), root(dual, j)
                if mode != 'weld' and a == b and local and (mode == 'open' or cut and edge != zone):
                    continue
                dual[a] = b
                for x, y in corners:
                    parent[root(parent, x)] = root(parent, y)
            if len({root(dual, i) for i in range(len(dual))}) != 1:
                continue
            roots = [root(parent, i) for i in range(len(parent))]
            cost = sum(row[0] for row in rows if any(roots[x] != roots[y] for x, y in row[3]))
            if cost < old - 1e-10:
                _, first, inverse = np.unique(roots, return_index=True, return_inverse=True)
                yield faces.ravel()[first], inverse.reshape(-1, 3)


def groups(options, size, blocked, members=None):
    graph = defaultdict(dict)
    for (a, b), rows in options.items():
        graph[a][b] = graph[b][a] = sum(s for s, _ in rows)
    scores = {}
    for seed in graph:
        frontier = {(seed,)}
        for _ in range(size - 1):
            choices = {tuple(sorted((*g, x))) for g in frontier for y in g
                       for x in graph[y] if x not in g}
            ranked = {g: sum(graph[a].get(b, 0) for a, b in combinations(g, 2))
                      for g in choices if g not in blocked}
            frontier = sorted(ranked, key=lambda g: (-ranked[g], g))[:6]
        scores.update({g: ranked[g] for g in frontier})
    taken = set()
    def priority(g):
        faces = sum(len(members[k]) for k in g) if members is not None else 0
        return faces, -scores[g], g
    for g in sorted(scores, key=priority):
        if taken.isdisjoint(g):
            taken.update(g)
            yield g


def sleeve_fit(old, trial, weights):
    """Fit a single rotation and retain the original sleeve edge directions."""
    def unit(t):
        d = np.roll(t, -1, axis=1) - t
        z = d[..., 0] + 1j*d[..., 1]
        return z / np.maximum(abs(z), 1e-30)
    turn = unit(old) * np.conj(unit(trial))
    angle = np.angle(np.sum(turn * weights[:, None]))
    if np.max(abs(np.angle(turn * np.exp(-1j*angle)))) > np.deg2rad(5):
        return None
    c, s = np.cos(angle), np.sin(angle)
    return trial @ np.array([[c, s], [-s, c]])


def direction_fit(v, f, ids, trial, growth):
    local = {k: growth[i] for k, i in enumerate(ids)}
    return plan.cut.align(v, f[ids], trial, np.zeros(len(ids), int), local)


def detail_regions(v, f, adjacent, parts, locked):
    """Conservative normalized bounds for Y-up T-pose accessory shells."""
    shells, sizes = panels.components(len(f), [p for p in adjacent if len(p) == 2])
    shells = np.asarray(shells)
    unit = (v - v.min(0)) / np.maximum(np.ptp(v, axis=0), 1e-12)
    groups = defaultdict(list)
    for shell, size in enumerate(sizes):
        ids = np.flatnonzero(shells == shell)
        if locked[ids].any() or np.any(parts[ids] != 'other'):
            continue
        pts = unit[f[ids]].reshape(-1, 3)
        lo, hi = pts.min(0), pts.max(0)
        if hi[1] < .14:
            name = 'footwear'
        elif lo[1] < .15 and .4 < hi[1] < .69:
            name = 'lower_body'
        elif .73 < lo[1] and hi[1] < .82 and (hi[2] < .16 or lo[2] > .84):
            name = 'hands'
        elif .69 < lo[1] and hi[1] < .80 and lo[2] > .37 and hi[2] < .63:
            name = 'chest_detail'
        elif .38 < lo[1] and hi[1] < .65:
            name = 'skirt_detail'
        else:
            continue
        groups[name].extend(ids)
    return {key: np.asarray(ids) for key, ids in groups.items()}


def edge_fit(faces, layout, split, edge):
    """Join one boundary edge by a direct similarity without re-unwrapping."""
    spans = (faces[:split], faces[split:])
    sides = (layout[:split], layout[split:])
    ends = []
    for mesh, uv in zip(spans, sides):
        rows = np.flatnonzero(np.isin(mesh, edge).sum(axis=1) == 2)
        if len(rows) != 1:
            return None
        i = rows[0]
        ends.append(np.array([uv[i, list(mesh[i]).index(k)] for k in edge]))
    dst, src = ends
    fit = uv_chart_merge.similarity_from_pairs(src, dst)
    if fit is None or not .8 <= fit['scale'] <= 1.25:
        return None
    result = layout.copy()
    result[split:] = sides[1] @ fit['R'].T * fit['scale'] + fit['t']
    for vertex, start, end in zip(edge, src, dst):
        mask = (spans[1] == vertex) & np.all(sides[1] == start, axis=2)
        result[split:][mask] = end
    return result


def region_links(labels, links, regions):
    owner = np.full(len(labels), -1)
    for k, ids in enumerate(regions.values()):
        owner[ids] = k
    for label in np.unique(labels[owner >= 0]):
        mask = labels == label
        if len(np.unique(owner[mask])) > 1:
            owner[mask] = -1
    return [(a, b, s) for a, b, s in links if labels[a] != labels[b]
            and owner[a] >= 0 and owner[a] == owner[b]], owner


def pair_details(v, f, layout, labels, edges, adjacent, regions, limit, min_dot=0.):
    """Match disjoint charts per nonmanifold edge. Only UV corners and labels change."""
    region = np.full(len(f), -1)
    for k, ids in enumerate(regions.values()):
        region[ids] = k
    for label in np.unique(labels[region >= 0]):
        mask = labels == label
        if np.unique(region[mask]).size > 1:
            region[mask] = -1
    normals = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    weights = np.linalg.norm(normals, axis=1)
    normals /= np.maximum(weights[:, None], 1e-18)

    def score(rows):
        return len(rows), sum(row[0] for row in rows)

    def matching(faces, edge):
        if len(faces) < 2:
            return []
        i, *tail = faces
        best = matching(tail, edge)

        def forward(index):
            return f[index, (list(f[index]).index(edge[0]) + 1) % 3] == edge[1]

        for j in tail:
            if region[i] < 0 or region[i] != region[j] or labels[i] == labels[j]:
                continue
            dot = float(normals[i] @ normals[j])
            if dot < min_dot or forward(i) == forward(j):
                continue
            left, right = sorted([np.flatnonzero(labels == labels[k]) for k in (i, j)],
                                 key=len, reverse=True)
            ids = np.r_[left, right]
            trial = edge_fit(f[ids], layout[ids], len(left), edge)
            if trial is None or not panels.acceptable(weights[ids], trial, limit):
                continue
            if not winding_ok(v, f[ids], trial):
                continue
            rest = [k for k in tail if labels[k] not in (labels[i], labels[j])]
            option = [(dot, i, j, ids, trial)] + matching(rest, edge)
            if score(option) > score(best):
                best = option
        return best

    # Bound the exponential matching search on high-valence input.
    candidates = [(edge, faces) for edge, faces in zip(edges, adjacent)
                  if 3 <= len(faces) <= 6 and (region[faces] >= 0).any()]
    counts = defaultdict(int)
    for edge, faces in sorted(candidates, key=lambda x: -np.linalg.norm(v[x[0][0]] - v[x[0][1]])):
        for _, i, j, ids, trial in matching(faces, edge):
            layout[ids] = trial
            labels[ids] = labels[ids[0]]
            counts[list(regions)[region[i]]] += 1
    return dict(counts)


def slit_candidates(faces, layout, paths_only=False):
    """Close successive edges from a slit tip without welding unrelated UV fans."""
    keys = np.column_stack((faces.ravel(), layout.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    mesh = inverse.reshape(-1, 3)
    ends = defaultdict(list)
    for edge, fs in zip(*panels.metrics.build_edges(faces)):
        if len(fs) != 2:
            continue
        pairs = [tuple(sorted(int(mesh[i, np.argmax(faces[i] == x)]) for i in fs)) for x in edge]
        a, b = pairs
        if all(x == y for x, y in pairs):
            continue
        ends[a].append(b)
        ends[b].append(a)
    paths = []
    for start in ends:
        if start[0] != start[1]:
            continue
        for node in ends[start]:
            path = []
            prev = start
            while node[0] != node[1] and node not in path:
                path.append(node)
                following = [p for p in ends[node] if p != prev]
                if len(following) != 1:
                    break
                prev, node = node, following[0]
            if path:
                paths.append(path)
    if paths_only:
        yield from paths
        return
    seen = set()
    for size in (None, 16, 8, 4, 2, 1):
        for path in paths:
            subset = tuple(sorted(path[:size]))
            if subset in seen:
                continue
            seen.add(subset)
            remap = np.arange(len(unique))
            for x, y in subset:
                remap[y] = x
            used, index = np.unique(remap[mesh], return_inverse=True)
            yield unique[used, 0].astype(int), index.reshape(-1, 3), len(subset)


def nearest_rotation(jac):
    """Closest proper 2D rotation per triangle, with identity for ties."""
    a, b, c, d = jac.reshape(-1, 4).T
    angle = np.arctan2(c-b, a+d)
    co, si = np.cos(angle), np.sin(angle)
    return np.stack((co, -si, si, co), axis=1).reshape(jac.shape)


def direction_cones(ref, degrees=4.5):
    """Two half-planes per edge in rest coordinates, applied to the local Jacobian."""
    edge = np.roll(ref,-1,axis=1)-ref
    tangent = edge / np.linalg.norm(edge,axis=2,keepdims=True)
    normal = tangent[...,::-1]*[-1.,1.]
    slope = np.tan(np.deg2rad(degrees))
    planes = np.stack((normal-slope*tangent,-normal-slope*tangent),axis=2)
    return (tangent[:,:,None,:,None]*planes[:,:,:,None,:]).reshape(-1,6,4)


def cone_penalty(jac, cones):
    """Squared distance penalty and half-gradient, as used by local_weld."""
    residual = np.maximum((cones @ jac.reshape(-1,4,1)),0.)
    return float(np.sum(residual**2)), (cones.transpose(0,2,1) @ residual).reshape(jac.shape)


def local_weld(mesh, old, rings=8, arap=False, direction_weight=0., growth_uv=None):
    """Relax only a UV neighbourhood of welded corners using the input as rest shape."""
    from scipy.optimize import minimize
    mesh = np.asarray(mesh)
    rest = np.asarray(old, dtype=float)
    points = np.zeros((mesh.max()+1, 2))
    np.add.at(points, mesh, rest)
    points /= np.bincount(mesh.ravel())[:, None]
    active = np.zeros(len(points), bool)
    active[mesh[np.linalg.norm(points[mesh]-rest, axis=2) > 1e-12]] = True
    if growth_uv is not None:
        active[mesh[growth_uv[:,1] > 0]] = True
    if not active.any():
        return rest.copy()
    for _ in range(rings):
        active[mesh[active[mesh].any(axis=1)]] = True
    mask = active[mesh].any(axis=1)
    tri, ref = mesh[mask], rest[mask]
    base = ref[:, 1:] - ref[:, :1]
    areas = np.linalg.det(base)
    if np.any(areas <= 1e-14):
        raise ValueError('expected positive UV area')
    scale = np.sqrt(np.median(areas))
    inv = np.linalg.inv(base / scale)
    weights = np.clip(areas / scale**2, .2, 5.)
    origin = points.copy()
    factor = None
    if arap and active.sum() <= 3072:
        # Precondition with the rest-shape stiffness. Bound dense storage on large charts.
        from scipy.sparse import coo_matrix
        from scipy.linalg import solve_triangular
        basis = np.concatenate((-inv.sum(axis=2, keepdims=True), inv), axis=2)
        lap = basis.transpose(0, 2, 1) @ basis * weights[:, None, None]
        ii, jj = np.broadcast_arrays(tri[:, :, None], tri[:, None, :])
        matrix = coo_matrix((lap.ravel(), (ii.ravel(), jj.ravel())), shape=(len(points),)*2)
        block = matrix.tocsr()[active][:, active].toarray()
        factor = np.linalg.cholesky(block + np.eye(len(block))*1e-6)
    if growth_uv is not None:
        down = np.zeros((len(tri),2,2))
        down[:,:,1] = growth_uv[mask]
    cones = direction_cones(ref) if direction_weight else None
    area_weight = 16 if arap else 4

    def energy(x):
        step = x.reshape(-1, 2)
        if factor is not None:
            step = solve_triangular(factor.T, step, check_finite=False)
        points[active] = origin[active] + scale*step
        q = points[tri]
        jac = inv @ ((q[:, 1:] - q[:, :1])/scale)
        a, b, c, d = jac.reshape(-1, 4).T
        det = a*d-b*c
        cof = np.stack((d,-c,-b,a), axis=1).reshape(jac.shape)
        diff = jac - (nearest_rotation(jac) if arap else np.eye(2))
        barrier = np.minimum(det-.55, 0)
        sq = np.sum(diff**2, axis=(1, 2))
        cost = weights @ (sq + area_weight*(det-1)**2) + 100*(barrier @ barrier)
        # Penalize concentrated shear even when the determinant stays near one.
        if arap:
            cost += .25*(sq @ sq)
        shape_weight = weights + .5*sq if arap else weights
        grad = shape_weight[:, None, None]*diff + (area_weight*weights*(det-1)+100*barrier)[:, None, None]*cof
        if growth_uv is not None:
            violation = np.maximum(np.sum(jac*down,axis=(1,2))+.01,0.)
            cost += 5000*(violation @ violation)
            grad += 5000*violation[:,None,None]*down
        if cones is not None:
            penalty, derivative = cone_penalty(jac, cones)
            cost += direction_weight*penalty
            grad += direction_weight*derivative
        g = inv.transpose(0,2,1) @ grad
        total = np.zeros_like(points)
        np.add.at(total, tri[:, 1:], g)
        np.add.at(total, tri[:, 0], -g.sum(axis=1))
        direction = total[active]
        if factor is not None:
            direction = solve_triangular(factor, direction, lower=True, check_finite=False)
        return cost, 2*direction.ravel()

    result = minimize(energy, np.zeros(2*active.sum()), jac=True, method='L-BFGS-B',
                      options={'maxiter': 400 if arap else 350, 'maxcor': 6})
    energy(result.x)
    trial = points[mesh]
    trial[~active[mesh]] = rest[~active[mesh]]
    return trial


def paid_slits(v, faces, old, paid):
    """Rank prefix welds by actual two-face gap length, excluding nonmanifold joins."""
    keys, index = np.unique(np.column_stack((faces.ravel(), old.reshape(-1, 2))),
                            axis=0, return_inverse=True)
    corners = index.reshape(-1, 3)
    rows = []
    for edge, pair in zip(*panels.metrics.build_edges(faces)):
        if len(pair) != 2 or tuple(sorted(edge)) not in paid:
            continue
        ends = [[corners[i, np.argmax(faces[i] == x)] for i in pair] for x in edge]
        if np.max(abs(keys[np.array(ends)[:, 0], 1:] - keys[np.array(ends)[:, 1], 1:])) > 1e-4:
            rows.append((ends, np.linalg.norm(v[edge[0]] - v[edge[1]])))
    if not rows:
        return
    pairs = np.array([p for p, _ in rows])
    lengths = np.array([s for _, s in rows])
    options = {}
    for path in slit_candidates(faces, old, paths_only=True):
        for n in sorted({len(path), len(path)*3//4, len(path)//2, len(path)//4, 2, 1}):
            if not 0 < n <= len(path):
                continue
            subset = tuple(sorted(path[:n]))
            remap = np.arange(len(keys))
            for x, y in subset:
                remap[y] = x
            closed = (remap[pairs[:, :, 0]] == remap[pairs[:, :, 1]]).all(axis=1)
            if closed.any():
                options[subset] = float(lengths[closed].sum())
    for subset, gain in sorted(options.items(), key=lambda p: -p[1]):
        remap = np.arange(len(keys))
        for x, y in subset:
            remap[y] = x
        yield gain, np.unique(remap[corners], return_inverse=True)[1].reshape(-1, 3)


def root_turn_ok(before, after):
    """Reject new backwards samples even when area-weighted averages improve."""
    if before.shape != after.shape:
        return False
    turn = np.angle(np.exp(1j*(after-before)))
    return bool(before.size and np.max(abs(turn)) <= np.deg2rad(15)
                and not np.any((abs(before) <= np.pi/2) & (abs(after) > np.pi/2)))


def multi_arap(v, f, layout, labels, weights, edges, adjacent, regions, limit, delta, steps):
    """Greedy best feasible prefix per chart, rebuilding remaining paths after each weld."""
    paid = {tuple(sorted(e)) for e, p in zip(edges, adjacent) if len(p) == 2}
    owner = np.full(len(f), -1)
    fields = []
    for j, ids in enumerate(regions.values()):
        owner[ids] = j
        fields.append(plan.cut.hair.field(v, f, ids))
    row = dict(accepted=0, trials=0, picks=[], rejected=defaultdict(int))
    for label in np.unique(labels):
        ids = np.flatnonzero(labels == label)
        ref = layout[ids].copy()
        if (len(ids) < 3 or np.any(weights[ids] <= 0) or np.ptp(owner[ids])
                or np.any(np.linalg.det(ref[:, 1:] - ref[:, :1]) <= 1e-14)):
            continue
        group = owner[ids[0]]
        if group >= 0:
            field = fields[group]
            hair = plan.cut.hair
            try:
                samples, initial, _ = hair.angles(v, f, ids, layout, field)
            except ValueError:
                continue
            local = {k: field[i] for k, i in enumerate(ids)}
        for _ in range(steps):
            old = layout[ids]
            for gain, mesh in paid_slits(v, f[ids], old, paid):
                row['trials'] += 1
                trial = local_weld(mesh, old, 16, True)
                if not np.isfinite(trial).all() or not panels.acceptable(weights[ids], trial, limit):
                    row['rejected']['geometry'] += 1
                    continue
                if not stretch_ok(weights[ids], ref, trial, labels[ids], delta):
                    row['rejected']['stretch'] += 1
                    continue
                if group < 0:
                    trial = sleeve_fit(ref, trial, weights[ids])
                else:
                    try:
                        prev = hair.stats(*hair.angles(v, f, ids, layout, field)[1:])
                        trial, stats = cap_fit(v, f, ids, trial, field, prev)
                        indices, current, _ = hair.angles(v, f[ids], np.arange(len(ids)), trial, local)
                        if (not np.array_equal(samples, ids[indices]) or not root_turn_ok(initial, current)
                                or any(stats[k] > prev[k]+1e-10 for k in ('error_deg', 'rev90', 'rev120'))):
                            trial = None
                    except ValueError:
                        trial = None
                if trial is None:
                    row['rejected']['direction'] += 1
                    continue
                if not winding_ok(v, f[ids], trial):
                    row['rejected']['winding'] += 1
                    continue
                layout[ids] = (trial-trial.mean((0, 1))) * np.sqrt(area(ref)/area(trial))
                row['accepted'] += 1
                row['picks'].append(dict(first_face=int(ids[0]), length=gain, hair=bool(group >= 0)))
                break
            else:
                break
    print(row['trials'], row['accepted'], dict(row['rejected']), flush=True)
    return row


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
            trial = local_weld(mesh.reshape(-1, 3), old, radius, arap)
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


def trim_slits(v, f, layout, labels, locked, weights, work, blender, limit, delta=None, growth=None, cap=False):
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
        trial = local_weld(index.reshape(-1,3),rest,6,True,growth_uv=growth)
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


def strand_faces(f, seed):
    """Select an isolated two-face-connected strand by zero-based seed triangle."""
    if not 0 <= seed < len(f):
        raise ValueError("strand seed outside mesh")
    adj = panels.metrics.build_edges(f)[1]
    shell = np.asarray(panels.components(len(f), [p for p in adj if len(p)==2])[0])
    return np.flatnonzero(shell == shell[seed])


def replan_cap(v, f, ids, layout, work, blender, limit, protect=False):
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
    if protect:
        configs = ((.10, .5, 10.), (.12, 1., 16.), (.14, .75, 8.))
    for fraction, bias, crease in configs:
        dist, flow, *_ = cut.hair.direction.build_growth_field(
            p, q, domain, top_frac=fraction*np.ptp(p[:, 1]))
        guides = cut.longitudinal(p, q, dist, flow, bias, crease)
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
            groups, _ = cut.cluster(p, q, trial, growth, 1)
            aligned, stats = cut.align(p, q, trial, groups, growth)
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
            if not panels.acceptable(weights, aligned, limit):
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
        raise ValueError('no valid crown candidate: ' + str(rows))
    _, winner, aligned = best
    layout[ids] = (aligned-aligned.mean((0, 1))) * np.sqrt(area(layout[ids])/area(aligned))
    return dict(accepted=1, candidates=rows, winner=winner)


def cap_rotation(radians, weights, baseline):
    """Search rigid rotations without increasing either reversed-area fraction."""
    angles = np.deg2rad(np.arange(-180, 180))
    diff = np.abs((radians[None, :] + angles[:, None] + np.pi) % (2*np.pi) - np.pi)
    weights = weights / weights.sum()
    feasible = np.ones(len(angles), bool)
    for threshold, key in ((90, 'rev90'), (120, 'rev120')):
        # Keep a small margin at the strict 90/120 degree readback thresholds.
        fraction = ((diff > np.deg2rad(threshold) - 1e-8) * weights).sum(axis=1)
        feasible &= fraction <= baseline[key] + 1e-10
    error = np.sum(diff * weights, axis=1)
    return angles[np.argmin(np.where(feasible, error, np.inf))] if feasible.any() else 0.


def cap_fit(v, f, ids, trial, growth, baseline):
    hair = plan.cut.hair
    local = {k: growth[i] for k, i in enumerate(ids)}
    _, radians, weights = hair.angles(v, f[ids], np.arange(len(ids)), trial, local)
    angle = cap_rotation(radians, weights, baseline)
    c, s = np.cos(angle), np.sin(angle)
    return trial @ np.array([[c, s], [-s, c]]), hair.stats(radians + angle, weights)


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


def palm_cuts(p, q, penalty):
    '''Split a flat T-pose hand along its dorsal/palmar silhouette.'''
    tri = np.asarray(p)[q]
    normal = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import maximum_flow, breadth_first_order
    edges, adj = panels.metrics.build_edges(np.asarray(q))[:2]
    pairs = [(tuple(e), i, j) for e, a in zip(edges, adj) if len(a) == 2 for i,j in [a]]
    n = len(q)
    lengths = np.linalg.norm(tri[:, 0] - tri[:, 1], axis=1)
    scale = np.median(lengths)
    if scale <= 0:
        raise ValueError("invalid hand scale")
    # Unary costs measure projected area. Dual edges charge for cut length.
    rows = [(n,i,w) if w > 0 else (i,n+1,-w) for i,w in enumerate(normal[:,1]/scale**2)]
    for (a,b),i,j in pairs:
        cost = penalty*np.linalg.norm(np.asarray(p[a])-p[b])/scale
        rows.extend([(i,j,cost),(j,i,cost)])
    x,y,w = zip(*rows)
    graph = csr_matrix(((np.array(w)*10000).astype(int),(x,y)), shape=(n+2,n+2))
    residual = graph - maximum_flow(graph,n,n+1).flow
    residual.eliminate_zeros()
    side = np.zeros(n+2,bool)
    side[breadth_first_order(residual,n,return_predecessors=False)] = True
    return {e for e,i,j in pairs if side[i]!=side[j]}


def unwrap_hands(v, f, ids, layout, weights, work, blender, limit):
    return unwrap_silhouette(v, f, ids, layout, weights, work, blender, limit, axis=1)


def unwrap_silhouette(v, f, ids, layout, weights, work, blender, limit, axis):
    import uv_semantic_seam as seam
    active = ids[weights[ids] > 0]
    if not len(active):
        raise ValueError('no usable silhouette')
    p, q, _ = seam.build_local_mesh(v, f, active)
    path = work / 'silhouette.obj'
    options = []
    for penalty in (1., 2., 3.):
        cut = palm_cuts(np.asarray(p)[:, [0, axis, 3-axis]], q, penalty)
        if cut:
            length = sum(np.linalg.norm(np.asarray(p[i])-p[j]) for i,j in sorted(cut))
            options.append((float(length), penalty, cut))
    for rank, (length, penalty, cut) in enumerate(sorted(options), 1):
        seam.run_blender_lscm_unwrap(p, q, cut, str(path), method='MINIMUM_STRETCH', blender=blender)
        _, faces, corners, tex = panels.metrics.load_obj(path)
        if not np.array_equal(faces, q):
            raise ValueError('silhouette unwrap changed face order')
        trial = tex[corners]
        if panels.acceptable(weights[active], trial, limit) and winding_ok(v, f[active], trial):
            layout[active] = (trial - trial.mean((0, 1))) * np.sqrt(area(layout[active]) / area(trial))
            return dict(accepted=1, rank=rank, candidates=len(options), penalty=penalty,
                        length=length, preserved=len(ids)-len(active))
    raise ValueError('no valid silhouette unwrap')


def torso_paths(p, q, visible=frozenset()):
    """Connect neckline, cuffs and hem on a Y-up shirt, including isolated triangular holes."""
    import uv_semantic_seam as seam
    counts, edges, boundary = seam.edge_info(q)
    loops = seam.boundary_loops(p, boundary)
    pin = [ring for ring in loops if len(ring) == 3]
    loops = [ring for ring in loops if len(ring) != 3]
    if len(loops) != 4 or len(p) - len(edges) + len(q) != -2 - len(pin) or max(counts.values()) > 2:
        return
    left, hem, neck, right = sorted(loops, key=lambda ring: p[ring, 2].mean())
    if p[hem, 1].mean() > p[neck, 1].mean():
        hem, neck = neck, hem
    if not (p[left, 2].max() < p[neck, 2].mean() < p[right, 2].min()):
        return
    mid = p[neck, 2].mean()
    height = np.ptp(p[:, 1])
    if height <= 0 or p[hem, 1].max() >= p[neck, 1].min():
        return
    def route(a, b, axis, target, strength):
        def cost(i, j):
            delta = ((p[i, axis] + p[j, axis]) / 2 - target) / height
            exposure = 4 if tuple(sorted((i, j))) in visible else 0
            return np.linalg.norm(p[i] - p[j]) * (1 + exposure + strength * delta**2)
        return set(seam.dijkstra_seam(p, edges, cost, a, b)[0])
    back = route(min(hem, key=lambda i: p[i, 0] + abs(p[i, 2]-mid)),
                 min(neck, key=lambda i: p[i, 0] + abs(p[i, 2]-mid)), 2, mid, 120)
    extra = set()
    for ring in pin:
        _, i, j = min((np.linalg.norm(p[i]-p[j]), i, j) for i in ring for j in hem)
        extra.update(route(i, j, 0, p[i, 0], 0))
    seen = set()
    for bias in (0., -.05, .05, .09):
        sides, shoulders = set(), []
        for sign, arm in ((-1, left), (1, right)):
            x = p[arm, 0].mean() + bias * height
            bottom = min(hem, key=lambda i: abs(p[i, 0]-x) - sign*p[i, 2])
            pit = min(arm, key=lambda i: p[i, 1])
            sides.update(route(bottom, pit, 0, x, 150))
            collar = max(neck, key=lambda i: sign*p[i, 2] + .4*p[i, 1])
            top = max(arm, key=lambda i: p[i, 1])
            shoulders.append(route(collar, top, 1, p[:, 1].max(), 150))
        for name, cut in [('side', sides | shoulders[0] | shoulders[1]),
                          ('single', sides | shoulders[0]), ('rear', sides | back),
                          ('back', back | shoulders[0] | shoulders[1])]:
            cut.update(extra)
            key = frozenset(cut)
            if key not in seen:
                seen.add(key)
                yield float(sum(np.linalg.norm(p[i]-p[j]) for i, j in cut)), name, bias, sorted(cut)


def unwrap_torso(v, f, ids, layout, weights, work, blender, limit):
    import uv_semantic_seam as seam
    # Leave zero-area source triangles untouched. Their UVs still undergo full atlas audit.
    active = ids[weights[ids] > 0]
    if not len(active):
        raise ValueError('no usable torso')
    p, q, _ = seam.build_local_mesh(v, f, active)
    unit = 1000. if np.abs(v).max() < 10 else 1.
    vis = panels.metrics.visible_faces(v[:, [2, 1, 0]] * [-unit, unit, unit], f)[0][active]
    edges, adjacent = panels.metrics.build_edges(np.asarray(q))[:2]
    visible = {tuple(edge) for edge, pair in zip(edges, adjacent) if len(pair) == 2 and vis[pair].all()}
    options = sorted(torso_paths(p, q, visible))
    for rank, (length, name, bias, cut) in enumerate(options, 1):
        path = str(work / 'shirt.obj')
        seam.run_blender_lscm_unwrap(p, q, cut, path, method='MINIMUM_STRETCH', blender=blender)
        _, faces, corners, tex = panels.metrics.load_obj(Path(path))
        if not np.array_equal(faces, q):
            raise ValueError('unwrap changed face order')
        trial = tex[corners]
        if not panels.acceptable(weights[active], trial, limit) or not winding_ok(v, f[active], trial):
            continue
        scale = np.sqrt(area(layout[active]) / area(trial))
        layout[active] = (trial - trial.mean((0, 1))) * scale
        return dict(accepted=1, candidates=len(options), rank=rank, length=length,
                    pattern=name, bias=bias, preserved=len(ids)-len(active))
    raise ValueError('no valid torso unwrap')


def leg_paths(p, q):
    """Y up, +X front. Require a single pants shell with two ankles and a waist."""
    import uv_semantic_seam as seam
    counts, edges, boundary = seam.edge_info(q)
    if len(p) - len(edges) + len(q) != -1 or max(counts.values(), default=0) > 2:
        return
    loops = sorted(seam.boundary_loops(p, boundary), key=lambda ring: p[ring, 1].mean())
    if len(loops) != 3 or len(boundary) != sum(map(len, loops)):
        return
    left, right, waist = loops
    height = np.ptp(p[:, 1])
    if height <= 0 or max(p[left + right, 1]) > p[:, 1].min() + .15 * height:
        return
    if min(p[waist, 1]) < p[:, 1].max() - .15 * height:
        return
    mid = (p[:, 2].min() + p[:, 2].max()) / 2
    if (p[left, 2].mean() - mid) * (p[right, 2].mean() - mid) >= 0:
        return
    axes = []
    for foot in (left, right):
        side = np.sign(p[foot, 2].mean() - mid)
        coefs, _ = seam.fit_axis_centerline(p[(p[:, 2] - mid) * side > 0])
        axes.append((foot, side, seam.axis_theta_fn(p, coefs)))
    seen = set()
    for fraction in (.25, .125, .375, .5):
        offset = np.ptp(p[waist, 2]) * fraction
        for penalty in (.1, .5, 3.):
            cut = set()
            for foot, side, theta in axes:
                target = min(waist, key=lambda i: p[i, 0] + 2 * abs(p[i, 2] - mid - side * offset))
                cut.update(seam.tube_seam(p, q, foot, [target], theta, np.pi, edges, penalty)[0])
            key = frozenset(cut)
            if key and key not in seen:
                seen.add(key)
                length = sum(np.linalg.norm(p[a] - p[b]) for a, b in cut)
                yield float(length), fraction, penalty, sorted(cut)


def unwrap_legs(v, f, ids, layout, weights, work, blender, limit):
    import uv_semantic_seam as seam
    if not len(ids):
        raise ValueError('no lower body shell')
    p, q, _ = seam.build_local_mesh(v, f, ids)
    _, adjacent = panels.metrics.build_edges(np.asarray(q))
    _, sizes = panels.components(len(q), [pair for pair in adjacent if len(pair) == 2])
    if len(sizes) != 1:
        raise ValueError('expected one connected lower body')
    options = sorted(leg_paths(p, q))
    for rank, (length, fraction, penalty, cut) in enumerate(options, 1):
        path = str(work / 'legs.obj')
        seam.run_blender_lscm_unwrap(p, q, cut, path, method='MINIMUM_STRETCH', blender=blender)
        _, faces, corners, tex = panels.metrics.load_obj(Path(path))
        if not np.array_equal(faces, q):
            raise ValueError('unwrap changed face order')
        trial = tex[corners]
        if not panels.acceptable(weights[ids], trial, limit) or not winding_ok(v, f[ids], trial):
            continue
        roots, _ = panels.metrics.up.uv_topo_face_labels(
            (faces + 1).tolist(), (corners + 1).tolist(), tex.tolist(), len(p))
        if len(set(roots)) != 1:
            continue
        scale = np.sqrt(area(layout[ids]) / area(trial))
        layout[ids] = (trial - trial.mean((0, 1))) * scale
        return dict(accepted=1, candidates=len(options), rank=rank, length=length,
                    waist_fraction=fraction, penalty=penalty)
    raise ValueError('no valid posterior leg unwrap')


def merge(v, f, ft, uv, work, blender, rounds, limit, recut=False, group_size=2, small_first=False,
          scope='body', edge_only=False, pair_nonmanifold=False, long_first=False, slit_rounds=0,
          boundary_weld=False, delta=None, tail_only=False, local_slit=False, arap=False, multi=0, strand_seed=None, protect_crown=False):
    edges, adjacent = panels.metrics.build_edges(f)
    if multi or pair_nonmanifold or slit_rounds or boundary_weld or scope in ('skirt', 'footwear', 'hands', 'legs', 'torso', 'cap', 'crown'):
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
            regions = {'cap': regions['cap']}
    if scope == 'body':
        protected = set(labels[locked])
        links = [(a, b, s) for a, b, s in links if labels[a] != labels[b]
                 and labels[a] not in protected and labels[b] not in protected]
    else:
        if scope in ('hair', 'cap'):
            for ids in regions.values():
                field = plan.cut.hair.field(v, f, ids)
                growth.update({i: field[i] for i in ids})
        elif scope == 'skirt':
            regions = {'skirt': np.flatnonzero((parts == 'skirt') & ~locked)}
        elif scope in ('details', 'footwear', 'hands', 'legs', 'torso'):
            regions = detail_regions(v, f, adjacent, parts, locked)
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
    history = []
    if scope == 'crown':
        ids = regions['cap']
        history.append(replan_cap(v, f, ids, layout, work, blender, limit, protect_crown))
        if strand_seed is not None:
            history[-1]['protection'] = protect_strand(v,f,ids,uv[ft],layout,limit)
        if history[-1]['accepted']:
            labels[ids] = next_id
        elif protect_crown:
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
        ids = np.flatnonzero((parts == 'torso') & ~locked)
        history.append(unwrap_torso(v, f, ids, layout, weights, work, blender, limit))
        labels[ids[weights[ids] > 0]] = next_id
        rounds = 0
    if scope == 'legs':
        ids = regions.get('lower_body', [])
        history.append(unwrap_legs(v, f, ids, layout, weights, work, blender, limit))
        labels[ids] = next_id
        rounds = 0
    blocked = set()
    for step in range(rounds):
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
        if not pairs:
            break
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
        if not jobs:
            continue
        if edge_only:
            trials = np.concatenate(fits)
        else:
            src, dst = work / 'batch.npz', work / 'batch.npy'
            np.savez(src, verts=np.concatenate(points), faces=np.concatenate(meshes))
            script = panels.SCRIPT
            if scope == 'skirt':
                script = script.replace("method='ANGLE_BASED'", "method='MINIMUM_STRETCH'")
            if scope == 'details':
                script = script.replace("method='ANGLE_BASED'", "method='CONFORMAL'")
            plan.uv_regen.blender_script(script, [str(src), str(dst), 'join'], blender)
            trials = np.load(dst).astype(float)
        offset = 0
        accepted = partial = rejected = discontinuous = unacceptable = 0
        direction_rejected = 0
        for pair, mesh, ids, single in jobs:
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
                trial = sleeve_fit(layout[ids], trial, weights[ids])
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
        history.append(dict(pairs=len(pairs), accepted=accepted, single=partial, rejected_exact=rejected,
                            candidates=len(jobs), discontinuous=discontinuous, unacceptable=unacceptable,
                            direction_rejected=direction_rejected))
        print(step, history[-1], flush=True)
    if scope in ('hair', 'cap'):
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
    if pair_nonmanifold:
        counts = pair_details(v, f, layout, labels, edges, adjacent,
                              detail_regions(v, f, adjacent, parts, locked), limit)
        history.append(dict(accepted=sum(counts.values()), nonmanifold=counts))
    tail_growth = None
    if scope == 'skirt':
        locked = owner < 0
    if scope == 'cap':
        locked = owner < 0
        tail_growth = growth
    elif tail_only:
        tail = plan.discover(v, f)['tail']
        locked = ~np.isin(np.arange(len(f)), tail)
        tail_growth = plan.cut.hair.field(v, f, tail)
    if multi:
        history.append(multi_arap(v, f, layout, labels, weights, edges, adjacent, regions, limit, delta, multi))
    if local_slit:
        history.append(shorten_longest(v, f, layout, labels, ~locked, weights, limit, delta, arap))
    for _ in range(slit_rounds):
        row = trim_slits(v, f, layout, labels, locked, weights, work, blender, limit, delta, tail_growth, cap=scope == 'cap')
        history.append(row)
        print(row, flush=True)
        if not row['accepted']:
            break
    if multi or pair_nonmanifold or slit_rounds or boundary_weld or scope in ('skirt', 'footwear', 'hands', 'legs', 'torso', 'cap', 'crown'):
        # Split only the temporary packing mesh along UV discontinuities.
        keys = np.column_stack((np.repeat(labels, 3), f.ravel(), layout.reshape(-1, 2)))
        unique, inverse = np.unique(keys, axis=0, return_inverse=True)
        return plan.cut.pack(v[unique[:, 1].astype(int)], inverse.reshape(-1, 3),
                             layout, work, blender), history
    keys = np.column_stack((np.repeat(labels, 3), layout.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    pts, tex, mesh, corners, _ = retry.legal.split_charts_to_seams(
        v, unique[:, 1:], f, inverse.reshape(-1, 3), list(members.values()))
    return plan.cut.pack(pts, mesh.astype(int), tex[corners.astype(int)], work, blender), history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--blender', default=plan.uv_regen.DEFAULT_BLENDER)
    parser.add_argument('--rounds', type=int, default=16)
    parser.add_argument('--protect-crown',action='store_true',help='try alternative longitudinal cuts with per-sample growth protection')
    parser.add_argument('--strand-seed', type=int, help='replan the isolated hair shell containing this zero-based face with --scope crown')
    parser.add_argument('--scope', choices=('body', 'hair', 'sleeve', 'details', 'footwear', 'hands', 'legs', 'torso', 'cap', 'crown', 'skirt'), default='body')
    parser.add_argument('--edge-only', action='store_true', help='fit detail islands along a single edge')
    parser.add_argument('--recut', action='store_true', help='rebuild local corner connectivity around shared edges')
    parser.add_argument('--group-size', type=int, choices=range(2, 6), default=2)
    parser.add_argument('--small-first', action='store_true', help='prioritize groups with fewer faces')
    parser.add_argument('--limit', type=float, choices=(2., 2.5, 3.), default=2.)
    parser.add_argument('--pair-nonmanifold', action='store_true',
                        help='post-process detail UVs on 3-6 face edges; use --rounds 0 for pairing alone')
    parser.add_argument('--long-first', action='store_true', help='recut long shared boundaries first')
    parser.add_argument('--slit-rounds', type=int, default=0, help='shorten internal UV cuts outside hair and sleeves')
    parser.add_argument('--boundary-weld', action='store_true', help='also close full interfaces, retaining cycles')
    parser.add_argument('--stretch-delta', type=float, help='maximum local p95 and p99 increase per operation')
    parser.add_argument('--tail-slits', action='store_true', help='target only ponytail in slit pass')
    parser.add_argument('--local-slit', action='store_true',
                        help='relax the longest skirt slit from existing UVs; use --scope skirt --rounds 0')
    parser.add_argument('--arap', action='store_true', help='use rotation-aware local slit relaxation')
    parser.add_argument('--arap-multi', type=int, default=0, help='max best slit welds per chart, body scope, rounds 0')
    args = parser.parse_args()
    if args.protect_crown and (args.scope != 'crown' or args.strand_seed is not None):
        parser.error('--protect-crown requires whole crown')
    if args.strand_seed is not None and args.scope != 'crown':
        parser.error('--strand-seed requires --scope crown')
    if args.arap_multi:
        if (args.arap_multi < 0 or args.scope != 'body' or args.rounds or args.slit_rounds
                or args.recut or args.pair_nonmanifold or args.long_first or args.boundary_weld):
            parser.error('--arap-multi requires standalone --scope body --rounds 0 and positive count')
        if args.stretch_delta is None:
            args.stretch_delta = .05
    if args.arap and not args.local_slit:
        parser.error('--arap requires --local-slit')
    if args.local_slit and (args.scope != 'skirt' or args.rounds or args.slit_rounds):
        parser.error('--local-slit requires --scope skirt --rounds 0 and no slit rounds')
    if args.scope in ('footwear', 'hands', 'legs', 'torso', 'crown') and (args.pair_nonmanifold or args.slit_rounds or args.recut
                                 or args.long_first or args.boundary_weld or args.stretch_delta is not None):
        parser.error('footwear/hands/legs/torso/crown is a standalone re-unwrap')
    if args.scope == 'skirt':
        if args.tail_slits or args.pair_nonmanifold:
            parser.error('skirt only processes skirt panels')
        args.long_first = True
    if args.scope == 'cap':
        if args.tail_slits or args.pair_nonmanifold:
            parser.error('cap only processes crown hair')
        args.long_first = True
    if args.boundary_weld:
        args.long_first = True
    if args.stretch_delta is not None and (not np.isfinite(args.stretch_delta) or args.stretch_delta < 0):
        parser.error('expected finite nonnegative stretch delta')
    if args.tail_slits and not args.slit_rounds:
        parser.error('--tail-slits requires --slit-rounds')
    if args.slit_rounds < 0:
        parser.error('negative slit rounds')
    if args.long_first:
        if args.group_size != 2 or args.edge_only:
            parser.error('--long-first requires pairwise re-unwrapping')
        args.recut = True
    if args.edge_only:
        if args.scope != 'details' or args.group_size != 2:
            parser.error('--edge-only requires detail pairs')
        args.recut = True
    if args.small_first and args.group_size == 2:
        parser.error('--small-first requires groups of 3 to 5')
    if args.group_size > 2 and not args.recut:
        parser.error('larger groups require --recut')
    if args.output.exists() or args.report.exists() or args.report.suffix.lower() != '.json' or args.output.suffix.lower() != '.obj':
        parser.error('use fresh OBJ and JSON paths')
    v, uv, f, ft = plan.core.load_obj(str(args.source))
    if not len(f) or any(len(row) != 3 for row in f):
        parser.error('expected triangles')
    f, ft = f.astype(int), ft.astype(int)
    if ft.min() < 0 or ft.max() >= len(uv) or f.min() < 0 or f.max() >= len(v):
        parser.error('incomplete mesh or UV')
    with tempfile.TemporaryDirectory(prefix='island_retry_') as tmp:
        packed, decisions = merge(v, f, ft, uv, Path(tmp), args.blender, args.rounds, args.limit,
                                  args.recut, args.group_size, args.small_first, args.scope, args.edge_only,
                                  args.pair_nonmanifold, args.long_first, args.slit_rounds,
                                  args.boundary_weld, args.stretch_delta, args.tail_slits, args.local_slit, args.arap, args.arap_multi, args.strand_seed, args.protect_crown)
    texture, indices = np.unique(packed.reshape(-1, 2), axis=0, return_inverse=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    retry.legal.write_uv_obj(args.output, v, texture, f, indices.reshape(-1, 3))
    before = panels.evaluate(args.source, v, f)
    after = panels.evaluate(args.output, v, f)
    semantic = plan.quality.semantic_audit(*plan.core.load_obj(str(args.output)), res=2048)
    verdict, reasons = plan.uv_verdict.judge(plan.uv_verdict.read_part(str(args.output), 2048))
    report = dict(source=str(args.source), before=before, after=after, history=decisions, scope=args.scope,
                  edge_only=args.edge_only, pair_nonmanifold=args.pair_nonmanifold, long_first=args.long_first,
                  limit=args.limit, recut=args.recut, group_size=args.group_size, small_first=args.small_first,
                  boundary_weld=args.boundary_weld, stretch_delta=args.stretch_delta, tail_slits=args.tail_slits,
                  slit_rounds=args.slit_rounds, local_slit=args.local_slit, arap=args.arap,
                  geometry=verdict, semantic=semantic['semantic_verdict'],
                  reasons=reasons + semantic['reasons'])
    if args.arap_multi:
        report['arap_multi'] = args.arap_multi
        report['arap'] = True
    if args.arap_multi or args.scope in ('hair', 'cap', 'crown'):
        _, saved, _, lookup = plan.core.load_obj(str(args.output))
        report['directions'] = {}
        audit_regions = plan.discover(v, f)
        if args.strand_seed is not None:
            report['strand_seed'] = args.strand_seed
            audit_regions['strand'] = strand_faces(f, args.strand_seed)
        for name, ids in audit_regions.items():
            hair = plan.cut.hair
            field = hair.field(v, f, ids)
            report['directions'][name] = [hair.stats(*hair.angles(v, f, ids, t, field)[1:])
                                          for t in (uv[ft], saved[lookup.astype(int)])]
    plan.write_json(args.report, report, indent=2)
    print(len(decisions), sum(row['accepted'] for row in decisions), verdict, report['semantic'], report['reasons'])
    return 0 if verdict in ('OK', 'SEAM_CLEAN') and report['semantic'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
