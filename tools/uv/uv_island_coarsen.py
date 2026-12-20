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
from tools.uv.uv_part_regions import detail_regions
from tools.uv import uv_params as _uv_params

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


def direction_cones(ref, degrees=4.5, guard=None):
    """Two half-planes per edge in rest coordinates, applied to the local Jacobian."""
    edge = np.roll(ref,-1,axis=1)-ref
    tangent = edge / np.linalg.norm(edge,axis=2,keepdims=True)
    if guard is not None:
        tangent = guard
    normal = tangent[...,::-1]*[-1.,1.]
    slope = np.tan(np.deg2rad(degrees))
    planes = np.stack((normal-slope*tangent,-normal-slope*tangent),axis=2)
    return (tangent[:,:,None,:,None]*planes[:,:,:,None,:]).reshape(-1,6,4)


def cone_penalty(jac, cones):
    """Squared distance penalty and half-gradient, as used by local_weld."""
    residual = np.maximum((cones @ jac.reshape(-1,4,1)),0.)
    return float(np.sum(residual**2)), (cones.transpose(0,2,1) @ residual).reshape(jac.shape)


def path_initial(v, faces, mesh, old, mode):
    """Seed the new topology only. ARAP still measures against the original UV."""
    count = np.bincount(mesh.ravel())
    def average(tri):
        result = np.zeros((len(count), 2))
        np.add.at(result, mesh, tri)
        return result / count[:, None]
    if mode == 'rigid':
        # Alternate per-face proper rigid fits and shared-corner consensus.
        pos = average(old)
        centered = old - old.mean(1, keepdims=True)
        for _ in range(6):
            target = pos[mesh]
            rot = nearest_rotation(centered.transpose(0, 2, 1) @ target)
            pos = average(centered @ rot + target.mean(1, keepdims=True))
        return pos
    from tools.uv import uv_disk_param as disk
    vertices = np.empty(len(count), int)
    vertices[mesh] = faces
    result = disk.slim_optimize(v[vertices], mesh.tolist(), range(len(mesh)),
                                maxiter=80 if mode == 'slim' else 0)
    ids = np.asarray(result['mesh']['face_cvs'])
    if len(np.unique(ids)) != len(count):
        raise ValueError('changed fan topology')
    remap = np.empty(len(count), int)
    remap[mesh] = ids
    if not np.array_equal(remap[mesh], ids):
        raise ValueError('split fan')
    pos = result['pos'][remap]
    pos -= pos.mean(0)
    if np.linalg.det(pos[mesh[:, 1:]]-pos[mesh[:, :1]]).sum() < 0:
        pos[:, 1] *= -1
    if not np.isfinite(pos).all() or np.any(np.linalg.det(pos[mesh[:, 1:]]-pos[mesh[:, :1]]) <= 0):
        raise ValueError('invalid seed orientation')
    rot = nearest_rotation((pos[mesh].reshape(-1, 2).T @ (old-old.mean((0, 1))).reshape(-1, 2))[None])[0]
    return (pos @ rot)*np.sqrt(area(old)/area(pos[mesh])) + old.mean((0, 1))


def untangle_seed(mesh, old, trial):
    """Seek a nearby positive seed. Only safe_relax must stay positive along its path."""
    start = np.zeros((mesh.max()+1, 2))
    start[mesh] = trial
    from scipy.optimize import minimize
    base = np.linalg.det(old[:, 1:]-old[:, :1])
    scale = np.sqrt(np.median(base))
    def untangle(x):
        a, b, c = (start[mesh]/scale+x.reshape(-1, 2)[mesh]).transpose(1, 0, 2)
        u, w = b-a, c-a
        gap = np.minimum(u[:,0]*w[:,1]-u[:,1]*w[:,0]-.25*base/scale**2, 0)
        du = gap[:,None]*w[:,::-1]*[1.,-1.]
        dw = gap[:,None]*u[:,::-1]*[-1.,1.]
        g = np.zeros_like(start)
        np.add.at(g, mesh, np.stack((-du-dw, du, dw), axis=1))
        return .5*(gap @ gap + .001*(x @ x)), g.ravel()+.001*x
    shift = minimize(untangle, np.zeros(start.size), jac=True, method='L-BFGS-B').x
    start += scale*shift.reshape(-1, 2)
    return start


def positive_step(edges, delta, floor=0.):
    """Limit motion before the first zero of any triangle, including double roots."""
    def cross(u, v):
        return u[:, 0]*v[:, 1]-u[:, 1]*v[:, 0]
    a, b = edges[:, 0], edges[:, 1]
    u, w = delta[:, 0], delta[:, 1]
    c = cross(a, b)-floor
    if not np.all(c > 0):
        raise ValueError('invalid start orientation')
    # Reciprocal roots of c + linear*t + quadratic*t**2.
    linear = cross(a, w)+cross(u, b)
    disc = linear**2-4*c*cross(u, w)
    inv = np.where(disc >= 0, (np.sqrt(np.maximum(disc, 0))-linear)/(2*c), 0.)
    return .9/max(.9, float(inv.max()))


def cone_step(slack, change):
    """Interior fraction before the first linear tangent constraint becomes tight."""
    if not np.all(slack > 0):
        raise ValueError('outside direction cone')
    shrinking = change < 0
    return min(1., .95*np.min(slack[shrinking]/-change[shrinking], initial=np.inf))


def safe_relax(energy, edges_at, x, margin=None):
    """Preconditioned L-BFGS with orientation-limited Armijo search."""
    history = []
    cost, g = energy(x)
    if not np.isfinite(cost):
        raise ValueError('invalid start orientation or energy')
    for _ in range(400):
        q = g.copy()
        alpha = []
        for s, y, rho in reversed(history):
            alpha.append(rho*(s @ q))
            q -= alpha[-1]*y
        if history:
            s, y, rho = history[-1]
            q *= (s @ y)/(y @ y)
        for s, y, rho in history:
            q += (alpha.pop()-rho*(y @ q))*s
        slope = g @ q
        if slope < 1e-16:
            break
        edges = edges_at(x)
        delta = edges_at(x-q)-edges
        step = positive_step(edges, delta)
        if margin is not None:
            step = min(step, cone_step(margin(edges), margin(delta)))
        for _ in range(30):
            z = x-step*q
            value, grad = energy(z)
            if value <= cost-1e-4*step*slope:
                break
            step *= .5
        else:
            break
        s, y = z-x, grad-g
        if s @ y > 1e-15:
            history = history[-5:]+[(s, y, 1./(s @ y))]
        x, g = z, grad
        if cost-value <= 1e-10*max(1., cost):
            break
        cost = value
    return x


def tail_penalty(log_ratio, limits):
    """Squared log-area hinges, exempting outliers above each percentile's upper rank.

    Ratios use the fixed rest median during descent. The final gate recomputes
    the actual median and linearly interpolated percentiles.
    """
    order = np.argsort(np.abs(log_ratio))
    half_grad = np.zeros_like(log_ratio)
    cost = 0.
    for q, bound in zip((.95, .99), limits):
        ids = order[:int(np.ceil((len(order)-1)*q))+1]
        z = log_ratio[ids]
        radius = max(0., np.log(bound)-.065)
        excess = z-np.clip(z, -radius, radius)
        cost += excess @ excess
        half_grad[ids] += excess
    return cost, half_grad


def chart_percentiles(weights, uv):
    r = weights/np.abs(np.linalg.det(uv[:,1:]-uv[:,:1]))
    r /= np.median(r)
    return np.percentile(np.maximum(r, 1/r), [95, 99])


def sigma_penalty(jac, floor):
    '''Squared singular-value deficits and half-gradient in rest UV coordinates.'''
    u,s,vh = np.linalg.svd(jac)
    d = np.minimum(s-floor,0.)
    return float(np.sum(d*d)), (u*d[:,None,:])@vh


def garment_axes(v, f, parts, uv):
    '''T-pose (+X front). Transport world tangents through each rest UV triangle.
    Uncertain projections and unclassified faces retain all three edge guards.
    '''
    def unit(x):
        return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-20)
    out = unit(np.roll(uv,-1,axis=1)-uv)
    center = v[f].mean(1)
    mid = (v[:,2].min()+v[:,2].max())/2
    for name in ('sleeve','skirt','lower_body','footwear'):
        for side in (-1,1):
            ids = np.flatnonzero((parts==name)&(np.where(center[:,2]<mid,-1,1)==side))
            if not len(ids):
                continue
            tri = v[f[ids]]
            e = tri[:,1:]-tri[:,:1]
            n = unit(np.cross(e[:,0],e[:,1]))
            c = center[ids]
            axis = np.tile([0.,-1.,0.],(len(ids),1))
            if name=='sleeve':
                axis[:] = [0.,0.,side]
            elif name=='lower_body' and np.ptp(c[:,1])>1e-8:
                # Smooth slice centres, sampled on both sides of each height.
                h = max(np.ptp(c[:,1])*.055,1e-8)
                grid = np.linspace(c[:,1].min(),c[:,1].max(),24)
                w = np.exp(-.5*((grid[:,None]-c[:,1])/h)**2)
                line = (w@c)/w.sum(1)[:,None]
                axis = unit(line[:-1]-line[1:])[np.clip(np.searchsorted(grid,c[:,1])-1,0,len(grid)-2)]
            elif name=='footwear':
                axis[:] = [1.,0.,0.]
                sole = c[:,1]<c[:,1].min()+.23*np.ptp(c[:,1])
                rim = sole & (abs(n[:,1])<.85)
                axis[rim] = unit(np.cross(n[rim],[0.,1.,0.]))
            tangent = axis-(axis*n).sum(1)[:,None]*n
            valid = np.linalg.norm(tangent,axis=1)>.2
            basis = np.repeat(tangent[:,None],3,axis=1)
            if name=='lower_body':
                basis[:,1] = np.cross(n,axis)
            mapped = basis@np.linalg.pinv(e)@(uv[ids,1:]-uv[ids,:1])
            valid &= np.linalg.norm(mapped,axis=2).min(1)>1e-15
            out[ids[valid]] = unit(mapped[valid])
    return out


def garment_turn(old, trial, axes):
    jac = np.linalg.solve(old[:,1:]-old[:,:1],trial[:,1:]-trial[:,:1])
    moved = axes@jac
    return float(np.rad2deg(np.max(abs(np.arctan2(
        axes[...,0]*moved[...,1]-axes[...,1]*moved[...,0],(axes*moved).sum(2))))))


def _natural_crease_mask(v, faces, corners):
    """Measure the same geometric fold for body and crown candidate search."""
    a, b, c = v[faces].transpose(1, 0, 2)
    normals = np.cross(b-a, c-a)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-30)
    pairs = normals[corners[:, 0] // 3]
    return np.sum(pairs[:, 0]*pairs[:, 1], axis=1) < np.cos(np.deg2rad(40))


def uv_island_count(layout, faces, edges, adjacent):
    """Count face charts for a full layout using the project's corner contract."""
    from tools.uv import uv_seam_metrics as metrics
    corners = np.arange(len(faces)*3, dtype=int).reshape(-1, 3)
    return len(np.unique(metrics.chart_id(faces, corners, layout.reshape(-1, 2), edges, adjacent)))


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
    for name, ids in detail_regions(v, f, adjacent, parts, parts != 'other').items():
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
            options = cut.joint_release(f[ids], old, base, cc, length, fold, release_mask,
                                        budget=4, min_depth=3, max_depth=8, pairs=1, screen=screen)
        else:
            options = cut.crease_paths(f[ids], old, base, cc, length, fold, 2, 12, min_depth=1, screen=screen)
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
                trial = local_weld(top, old, 24, True, guard=guard, growth_uv=flow, turn_flow=axis,
                                   sigma_floor=.5, safe=True)
            else:
                trial = local_weld(top, old, 6, True, guard=guard, direction_weight=50000 if group < 0 else 0,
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
                trial = sleeve_fit(old, trial, weights[ids])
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
            if not stretch_ok(weights[ids], old, trial, labels[ids], ctx["delta"]):
                raise ValueError('stretch')
            if not winding_ok(v, f[ids], trial):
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


def body_exchange(v,f,layout,labels,weights,edges,adjacent,regions,parts,limit,delta,budget,garment=False,
                  release=False, *, budget_summary=False):
    '''Rank paid slit exchanges globally. Disjoint charts permit one win per chart.'''
    ctx = dict(v=v, f=f, layout=layout, labels=labels, weights=weights, edges=edges,
               adjacent=adjacent, regions=regions, parts=parts, limit=limit, delta=delta,
               budget=budget, garment=garment, release=release, budget_summary=budget_summary)
    st = _init_body_exchange_state(ctx)
    _queue_body_exchange_options(ctx, st)
    return _run_body_exchange_trials(ctx, st)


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


_LOCAL_WELD_DEFAULTS = {
    "rings": 8, "arap": False, "direction_weight": 0., "growth_uv": None,
    "straighten": 0., "turn_flow": None, "seed": None, "safe": False,
    "world_area": None, "tail": None, "hard_cone": False,
    "sigma_floor": 0., "guard": None,
}
normalize_local_weld_params = _uv_params.make_param_normalizer(
    _LOCAL_WELD_DEFAULTS, "local_weld")
_LOCAL_WELD_LEGACY_KEYS = (
    "rings", "arap", "direction_weight", "growth_uv", "straighten",
    "turn_flow", "seed", "safe", "world_area", "tail", "hard_cone",
    "sigma_floor", "guard",
)


class _LocalWeldState:
    """一次 local_weld 求解的邻域、预条件与惩罚状态。"""

    def __init__(self, mesh, old, cfg):
        self.mesh = np.asarray(mesh)
        self.rest = np.asarray(old, dtype=float)
        self.cfg = cfg
        self._prepare_domain()
        if not self.active.any():
            return
        self._prepare_triangles()
        self._prepare_penalties()

    def _prepare_domain(self):
        cfg = self.cfg; mesh = self.mesh; rest = self.rest
        points = np.zeros((mesh.max()+1, 2))
        np.add.at(points, mesh, rest)
        points /= np.bincount(mesh.ravel())[:, None]
        active = np.zeros(len(points), bool)
        active[mesh[np.linalg.norm(points[mesh]-rest, axis=2) > 1e-12]] = True
        growth_uv = cfg["growth_uv"]
        if growth_uv is not None:
            if cfg["straighten"]:
                active[mesh[np.linalg.norm(growth_uv, axis=1) > 0]] = True
            active[mesh[growth_uv[:,1] > 0]] = True
        if cfg["safe"]:
            active[:] = True
        self.points = points
        self.active = active
        if not active.any():
            return
        for _ in range(cfg["rings"]):
            active[mesh[active[mesh].any(axis=1)]] = True

    def _prepare_triangles(self):
        mask = self.active[self.mesh].any(axis=1)
        tri, ref = self.mesh[mask], self.rest[mask]
        base = ref[:, 1:] - ref[:, :1]
        areas = np.linalg.det(base)
        if np.any(areas <= 1e-14):
            raise ValueError('expected positive UV area')
        scale = np.sqrt(np.median(areas))
        inv = np.linalg.inv(base / scale)
        weights = np.clip(areas / scale**2, .2, 5.)
        seed = self.cfg["seed"]
        if seed is not None:
            self.points[self.active] = seed[self.active]
        origin = self.points.copy()
        factor = None; solve_triangular = None
        if self.cfg["arap"] and self.active.sum() <= 3072:
            # Precondition with the rest-shape stiffness. Bound dense storage on large charts.
            from scipy.sparse import coo_matrix
            from scipy.linalg import solve_triangular as triangular_solver
            basis = np.concatenate((-inv.sum(axis=2, keepdims=True), inv), axis=2)
            lap = basis.transpose(0, 2, 1) @ basis * weights[:, None, None]
            ii, jj = np.broadcast_arrays(tri[:, :, None], tri[:, None, :])
            matrix = coo_matrix((lap.ravel(), (ii.ravel(), jj.ravel())), shape=(len(self.points),)*2)
            block = matrix.tocsr()[self.active][:, self.active].toarray()
            factor = np.linalg.cholesky(block + np.eye(len(block))*1e-6)
            solve_triangular = triangular_solver
        self.mask = mask; self.tri = tri; self.ref = ref; self.areas = areas
        self.scale = scale; self.inv = inv; self.weights = weights
        self.origin = origin; self.factor = factor; self.solve_triangular = solve_triangular

    def _prepare_penalties(self):
        cfg = self.cfg; mask = self.mask; tri = self.tri
        growth_uv = cfg["growth_uv"]
        down = None
        if growth_uv is not None:
            down = np.zeros((len(tri),2,2))
            down[:,:,1] = growth_uv[mask]
        self.down = down
        turn_planes = []
        turn_flow = cfg["turn_flow"]
        if turn_flow is not None:
            # Half planes bounding the transported tangent around its original direction.
            axis = turn_flow[mask]
            normal = axis[:, ::-1] * [-1., 1.]
            for sign in (-1, 1):
                bound = sign*normal - np.tan(np.deg2rad(14.5))*axis
                turn_planes.append(axis[:, :, None]*bound[:, None, :])
        self.turn_planes = turn_planes
        guard = cfg["guard"]
        self.cones = (direction_cones(self.ref, guard=None if guard is None else guard[mask])
                      if cfg["direction_weight"] else None)
        self.area_weight = 16 if cfg["arap"] else 4
        target = None
        if cfg["safe"] and cfg["world_area"] is not None:
            target = cfg["world_area"][mask]/self.areas
            target /= np.median(target)
        self.target = target

    def _edges_at(self, x):
        step = x.reshape(-1, 2)
        if self.factor is not None:
            step = self.solve_triangular(self.factor.T, step, check_finite=False)
        self.points[self.active] = self.origin[self.active] + self.scale*step
        q = self.points[self.tri]
        return (q[:, 1:] - q[:, :1])/self.scale

    def _energy(self, x):
        cfg = self.cfg
        arap = cfg["arap"]; safe = cfg["safe"]; growth_uv = cfg["growth_uv"]
        straighten = cfg["straighten"]; direction_weight = cfg["direction_weight"]
        inv = self.inv; weights = self.weights; tri = self.tri
        active = self.active; factor = self.factor; points = self.points
        jac = inv @ self._edges_at(x)
        a, b, c, d = jac.reshape(-1, 4).T
        det = a*d-b*c
        cof = np.stack((d,-c,-b,a), axis=1).reshape(jac.shape)
        diff = jac - (nearest_rotation(jac) if arap else np.eye(2))
        barrier = np.minimum(det-.55, 0)
        sq = np.sum(diff**2, axis=(1, 2))
        cost = weights @ (sq + self.area_weight*(det-1)**2) + 100*(barrier @ barrier)
        # Penalize concentrated shear even when the determinant stays near one.
        if arap:
            cost += .25*(sq @ sq)
        shape_weight = weights + .5*sq if arap else weights
        grad = shape_weight[:, None, None]*diff + (self.area_weight*weights*(det-1)+100*barrier)[:, None, None]*cof
        if safe:
            if not np.all(det > 0):
                return np.inf, np.zeros_like(x)
            cost += .5*np.sum(det-1-np.log(det))
            grad += .25*(1-1/det)[:, None, None]*cof
            if cfg["world_area"] is not None:
                log_ratio = np.log(det/self.target)
                cost += 100*(log_ratio @ log_ratio)
                grad += (100*log_ratio/det)[:, None, None]*cof
                if cfg["tail"] is not None:
                    bounds, pressure = cfg["tail"]
                    penalty, derivative = tail_penalty(log_ratio, bounds)
                    cost += pressure*penalty
                    grad += (pressure*derivative/det)[:, None, None]*cof
        if growth_uv is not None:
            down = self.down
            violation = np.maximum(np.sum(jac*down,axis=(1,2))+.01,0.)
            cost += 5000*(violation @ violation)
            grad += 5000*violation[:,None,None]*down
            if straighten:
                lateral = np.sum(jac[:,:,0]*down[:,:,1], axis=1)
                cost += straighten*(lateral @ lateral)
                grad[:,:,0] += straighten*lateral[:,None]*down[:,:,1]
        for plane in self.turn_planes:
            excess = np.maximum(np.sum(jac*plane, axis=(1,2)), 0.)
            cost += 500*(excess @ excess)
            grad += 500*excess[:,None,None]*plane
        if cfg["sigma_floor"]:
            penalty, derivative = sigma_penalty(jac,cfg["sigma_floor"]+.02)
            cost += 1000*penalty
            grad += 1000*derivative
        if self.cones is not None:
            penalty, derivative = cone_penalty(jac, self.cones)
            cost += direction_weight*penalty
            grad += direction_weight*derivative
        g = inv.transpose(0,2,1) @ grad
        total = np.zeros_like(points)
        np.add.at(total, tri[:, 1:], g)
        np.add.at(total, tri[:, 0], -g.sum(axis=1))
        direction = total[active]
        if factor is not None:
            direction = self.solve_triangular(factor, direction, lower=True, check_finite=False)
        return cost, 2*direction.ravel()

    def hard_cone_seed(self, minimize, x):
        cfg = self.cfg
        if not cfg["safe"] or not self.turn_planes:
            raise ValueError('cone requires safe steps and growth tangents')
        planes = np.stack(self.turn_planes)
        if cfg["growth_uv"] is not None:
            planes = np.concatenate((planes, self.down[None]))
        used = np.any(planes != 0, axis=(2,3))
        inv = self.inv; tri = self.tri; points = self.points
        factor = self.factor; active = self.active
        def margin(edges):
            return -np.einsum('pfij,fij->pf', planes, inv @ edges)[used]
        # Phase I only constructs an interior seed. No infeasible iterate is exported.
        def feasibility(z):
            jac = inv @ self._edges_at(z)
            a,b,c,d = jac.reshape(-1,4).T
            gap = np.minimum(a*d-b*c-.08, 0.)
            cross = np.maximum(np.einsum('pfij,fij->pf', planes,jac)+.005, 0.)*used
            grad = gap[:,None,None]*np.stack((d,-c,-b,a),axis=1).reshape(jac.shape)
            grad += np.einsum('pf,pfij->fij',cross,planes)
            g = inv.transpose(0,2,1) @ grad
            total = np.zeros_like(points)
            np.add.at(total,tri[:,1:],g)
            np.add.at(total,tri[:,0],-g.sum(axis=1))
            if factor is not None:
                total = self.solve_triangular(factor,total,lower=True,check_finite=False)
            return .5*(gap@gap+np.sum(cross**2)+1e-7*(z@z)),total.ravel()+1e-7*z
        if cfg["seed"] is None:
            x = minimize(feasibility,x,jac=True,method='L-BFGS-B',
                         options={'maxiter':600,'ftol':1e-13}).x
        e = self._edges_at(x)
        if not np.all(np.linalg.det(e)>0) or not np.all(margin(e)>0):
            raise ValueError('no interior seed')
        return x, margin


def local_weld(mesh, old, *legacy, params=None, **overrides):
    """Relax only a UV neighbourhood of welded corners using the input as rest shape.

    Optional configuration accepts a params mapping/keyword overrides; legacy
    positional arguments remain supported in their original order.
    """
    from scipy.optimize import minimize
    cfg = normalize_local_weld_params(params, **overrides)
    if len(legacy) > len(_LOCAL_WELD_LEGACY_KEYS):
        raise TypeError('local_weld() takes at most %d positional config arguments' % len(_LOCAL_WELD_LEGACY_KEYS))
    for key in _LOCAL_WELD_LEGACY_KEYS[:len(legacy)]:
        if key in overrides or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("local_weld() got multiple values for argument '%s'" % key)
    for key, value in zip(_LOCAL_WELD_LEGACY_KEYS, legacy):
        cfg[key] = value
    state = _LocalWeldState(mesh, old, cfg)
    if not state.active.any():
        return state.rest.copy()
    x = np.zeros(2*state.active.sum())
    margin = None
    if cfg["hard_cone"]:
        x, margin = state.hard_cone_seed(minimize, x)
    if cfg["safe"]:
        x = safe_relax(state._energy, state._edges_at, x, margin)
    else:
        x = minimize(state._energy, x, jac=True, method='L-BFGS-B',
                     options={'maxiter': 400 if cfg['arap'] else 350, 'maxcor': 6}).x
    state._energy(x)
    trial = state.points[state.mesh]
    trial[~state.active[state.mesh]] = state.rest[~state.active[state.mesh]]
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


def crown_moves(v, faces, old, paid, budget, depth=0):
    """Joint slit closures or a shorter release on a natural crease."""
    import uv_cut_relocation as cut
    mesh, edges, corners = cut.network(faces, old, paid)
    if not edges:
        return
    crease = _natural_crease_mask(v, faces, corners)
    lengths = np.linalg.norm(np.diff(v[edges], axis=1)[:, 0], axis=1)
    if depth:
        for gain, top, count in cut.crease_paths(faces, old, mesh, corners, lengths, crease, depth, budget):
            yield gain, top, f'path_{count}'
        return
    for kind, top, closed, k in cut.proposals(faces, old, edges, corners, mesh, lengths,
                                               budget, release_mask=crease):
        gain = lengths[closed].sum() - (lengths[k] if k is not None else 0.)
        yield float(gain), top, kind


_PROGRESSIVE_WELD_DEFAULTS = {
    "steps": 12, "area_floor": 0., "tangent": 0.,
    "independent": False, "patch": None,
}
normalize_progressive_weld_params = _uv_params.make_param_normalizer(
    _PROGRESSIVE_WELD_DEFAULTS, "progressive_weld")
_PROGRESSIVE_WELD_LEGACY_KEYS = (
    "steps", "area_floor", "tangent", "independent", "patch",
)


class _ProgressiveWeldState:
    """渐进焊缝一次求解的约束、patch 预算与当前坐标。"""

    def __init__(self, geometry, log, cfg):
        top, old, axis, forward = geometry
        self.old = old; self.axis = axis; self.forward = forward
        self.log = log; self.cfg = cfg; self.valid = False
        self._prepare_geometry(top)
        if self.valid and cfg["patch"] is not None:
            self._prepare_patch()

    def _prepare_geometry(self, top):
        old = self.old
        keys = np.column_stack((top.ravel(),old.reshape(-1,2)))
        unique, flat = np.unique(keys,axis=0,return_inverse=True)
        mesh = flat.reshape(top.shape)
        _, first, group = np.unique(unique[:,0],return_index=True,return_inverse=True)
        duplicate = np.flatnonzero(first[group]!=np.arange(len(unique)))
        if not len(duplicate):
            self.log['stop'] = 'no closure'
            return
        base = old[:,1:]-old[:,:1]
        scale = np.sqrt(np.median(np.linalg.det(base)))
        inv = np.linalg.inv(base/scale)
        pos = (unique[:,1:]-old[0,0])/scale
        target = first[group[duplicate]]
        gap = pos[duplicate]-pos[target]
        n = pos.size
        idx = (mesh[:,:,None]*2+np.arange(2)).reshape(-1,6)
        self.mesh = mesh; self.first = first; self.duplicate = duplicate
        self.base = base; self.scale = scale; self.inv = inv
        self.pos = pos; self.target = target; self.gap = gap
        self.n = n; self.idx = idx
        axis = self.axis
        normal = axis[:,::-1]*[-1.,1.]
        slope = np.tan(np.deg2rad(14.5))
        down = np.zeros((len(mesh),2,2))
        down[:,:,1] = self.forward
        planes = [axis[:,:,None]*(sign*normal-slope*axis)[:,None,:] for sign in (-1,1)]+[down]
        from scipy.sparse import coo_matrix, vstack
        cone = vstack([self._matrix(p) for p in planes]).tocsr()
        cone = cone[np.concatenate([np.any(p!=0,axis=(1,2)) for p in planes])]
        pair = np.stack((duplicate,target),axis=1)
        cols = (pair[:,None,:]*2+np.arange(2)[None,:,None]).reshape(-1,2)
        equality = coo_matrix((np.tile([1.,-1.],len(cols)),(np.repeat(np.arange(len(cols)),2),cols.ravel())),
                              shape=(len(cols),n)).tocsr()
        self.normal = normal; self.cone = cone; self.cols = cols
        self.equality = equality; self.valid = True

    def _matrix(self, planes):
        from scipy.sparse import coo_matrix
        grad = self.inv.transpose(0,2,1) @ planes
        basis = np.concatenate((-grad.sum(1,keepdims=True),grad),axis=1).reshape(-1,6)
        return coo_matrix((basis.ravel(),(np.repeat(np.arange(len(self.mesh)),6),self.idx.ravel())),
                          shape=(len(self.mesh),self.n)).tocsr()

    def _edges(self, p):
        return p[self.mesh[:,1:]]-p[self.mesh[:,:1]]

    def _prepare_patch(self):
        from scipy.sparse import vstack
        pair_ids, ring, budget, limit = self.cfg["patch"]
        area = np.linalg.det(self.base)[ring]
        area /= area.sum()
        inv = self.inv
        def stencil(w):
            return self._matrix(np.broadcast_to(w,inv.shape))
        # Bound differences of deformation gradients across the shared edge.
        blocks = []
        bounds = []
        for w in np.eye(4).reshape(4,2,2):
            x,y = stencil(w)[pair_ids]
            blocks.extend([x-y,y-x])
            bounds.extend([.08,.08])
        if limit:
            # |anti-conformal part| <= k * trace/2 implies condition <= limit.
            # Circumscribe the norm by eight supporting directions with inset.
            k = (limit-1)/(limit+1)*np.cos(np.pi/8)
            for t in np.arange(8)*np.pi/4:
                a,b = np.cos(t),np.sin(t)
                blocks.append(stencil([[a-k,b],[b,-a-k]])[pair_ids])
                bounds.extend([0.,0.])
        self.patch_ring = ring; self.patch_budget = budget; self.patch_limit = limit
        self.pair_ids = pair_ids; self.patch_area = area
        self.fixed = vstack(blocks).tocsr(); self.bounds = bounds

    def solve(self):
        from scipy.optimize import linprog
        from scipy.sparse import coo_matrix, vstack, eye, hstack
        cfg = self.cfg; log = self.log
        inv = self.inv; axis = self.axis; cone = self.cone
        equality = self.equality; cols = self.cols; gap = self.gap
        duplicate = self.duplicate; target = self.target; pos = self.pos
        n = self.n; mesh = self.mesh; normal = self.normal
        scale = self.scale; old = self.old; first = self.first
        area_floor = cfg["area_floor"]; tangent = cfg["tangent"]
        independent = cfg["independent"]; has_patch = cfg["patch"] is not None
        if has_patch:
            area = self.patch_area; ring = self.patch_ring
            budget = self.patch_budget; limit = self.patch_limit
            pair_ids = self.pair_ids; fixed = self.fixed; bounds = self.bounds
        progress = 0.
        log['path'] = []
        for _ in range(cfg["steps"]):
            e = self._edges(pos)
            jac = inv @ e
            det = np.linalg.det(jac)
            slack = -(cone @ pos.ravel())
            if np.any(slack<=0) or np.any(det<=0):
                log['stop'] = 'invalid start'
                return None
            a,b,c,d = jac.reshape(-1,4).T
            derivative = self._matrix(np.stack((d,-c,-b,a),axis=1).reshape(jac.shape))
            # Maximise simultaneous progress with an L1 displacement tie-break.
            eye_n = eye(n,format='csr')
            constraints = vstack((cone,-derivative,derivative)).tocsr()
            A = vstack((hstack((constraints,coo_matrix((constraints.shape[0],n+1)))),
                        hstack((eye_n,-eye_n,coo_matrix((n,1)))),
                        hstack((-eye_n,-eye_n,coo_matrix((n,1))))))
            # Within the active band forbid outward normal motion, leaving tangent
            # and inward displacements free. Reserve area relative to each rest face.
            normal_budget = np.minimum(slack*.95,np.maximum(0.,slack-tangent))
            reserve = min(.025,area_floor*.2,(1-area_floor)*.5)
            rhs = np.r_[normal_budget,(det-area_floor-reserve)*.6,det*.8,np.zeros(2*n)]
            if has_patch:
                extra = fixed
                room = np.asarray(bounds)-fixed@pos.ravel()
                if budget:
                    # Neighbours may give up area together, without individual equalities.
                    extra = vstack([fixed,-(derivative[ring].T@area)[None,:]])
                    room = np.r_[room,.6*(area@det[ring]-budget-.005)]
                A = vstack([A,hstack((extra,coo_matrix((len(room),n+1))))])
                rhs = np.r_[rhs,room]
            eq = hstack((equality,coo_matrix((len(cols),n)),gap.reshape(-1,1)))
            beq = np.zeros(len(cols))
            if independent:
                # Bound the remaining L-infinity gap per pair. Corners may slide
                # laterally or finish early, but all copies coincide at progress 1.
                radius = np.repeat(np.max(abs(gap),axis=1),2)
                residual = equality @ pos.ravel()
                block = hstack((equality,coo_matrix((len(cols),n))))
                A = vstack([A]+[hstack((sign*block,radius[:,None])) for sign in (-1,1)])
                rhs = np.r_[rhs,radius*(1-progress)+residual,radius*(1-progress)-residual]
                eq = beq = None
            res = linprog(np.r_[np.zeros(n),np.full(n,1e-5/n),-1.],A_ub=A,b_ub=rhs,
                          A_eq=eq,b_eq=beq,method='highs',
                          bounds=[(-2.,2.)]*n+[(0,None)]*n+[(0,min(.25,1-progress))])
            if not res.success or res.x[-1]<1e-7:
                log['stop'] = 'stalled'
                return None
            move = res.x[:n].reshape(-1,2)
            closing = progress+res.x[-1]>=1-1e-10
            if closing:
                move[duplicate] = pos[target]+move[target]-pos[duplicate]
            step = min(positive_step(jac, inv@self._edges(move),area_floor) if area_floor else positive_step(e,self._edges(move)),
                       cone_step(slack,-(cone@move.ravel())))
            if has_patch:
                while step>1e-9:
                    trial = pos+step*move
                    g = inv@self._edges(trial)
                    if (area@np.linalg.det(g[ring]) >= budget and
                            np.all(fixed@trial.ravel() <= np.asarray(bounds)+1e-8) and
                            (not limit or np.linalg.cond(g[pair_ids]).max()<=limit+1e-7)):
                        break
                    step *= .5
            if area_floor and step*res.x[-1]<1e-7:
                log['stop'] = 'area boundary'
                return None
            pos += step*move
            progress += step*res.x[-1]
            if closing and step==1:
                pos[duplicate] = pos[target]
            q = self._edges(pos)
            turn = np.einsum('fi,fij->fj',axis,inv@q)
            angle = np.abs(np.arctan2(np.sum(turn*normal,axis=1),np.sum(turn*axis,axis=1)))
            minimum = float(np.linalg.det(q).min()*scale**2)
            ratio = float(np.linalg.det(inv@q).min())
            if minimum<=1e-14 or ratio<=area_floor or np.any(cone@pos.ravel()>=0) or angle.max()>np.deg2rad(14.5):
                log['stop'] = 'numerical guard'
                return None
            log['path'].append(dict(progress=float(progress),min_area2=minimum,max_turn=float(np.degrees(angle.max()))))
            if tangent or area_floor:
                log['path'][-1].update(min_ratio=ratio,active=int(np.sum(slack<=tangent+1e-9)),
                    worst_gap=float(np.max(abs(equality@pos.ravel())/np.repeat(np.max(abs(gap),axis=1),2))),
                    weakest=int(np.argmin(np.linalg.det(inv@q))))
            if has_patch:
                g = inv@q
                log['path'][-1].update(ring_area=float(area@np.linalg.det(g[ring])),
                    pair_area=np.linalg.det(g[pair_ids]).tolist(),
                    pair_condition=float(np.linalg.cond(g[pair_ids]).max()),
                    gradient_jump=float(abs(g[pair_ids[0]]-g[pair_ids[1]]).max()))
            if closing and step==1:
                log['stop'] = 'closed'
                return pos[first]*scale+old[0,0]
        log['stop'] = 'step limit'
        return None


def progressive_weld(top, old, axis, forward, log, *legacy, **options):
    """Keep old UV copies distinct until their gaps reach zero on a safe path.

    Optional configuration accepts a params mapping or keyword overrides; legacy
    positional arguments remain supported in their original order.
    """
    params = options.pop("params", None)
    cfg = normalize_progressive_weld_params(params, **options)
    if len(legacy) > len(_PROGRESSIVE_WELD_LEGACY_KEYS):
        raise TypeError('progressive_weld() takes at most %d positional config arguments' % len(_PROGRESSIVE_WELD_LEGACY_KEYS))
    for key in _PROGRESSIVE_WELD_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("progressive_weld() got multiple values for argument '%s'" % key)
    for key, value in zip(_PROGRESSIVE_WELD_LEGACY_KEYS, legacy):
        cfg[key] = value
    if not (0 <= cfg["area_floor"] < 1 and 0 <= cfg["tangent"] < 1):
        raise ValueError('invalid continuation bounds')
    state = _ProgressiveWeldState((top, old, axis, forward), log, cfg)
    if not state.valid:
        return None
    return state.solve()

def cone_linear_status(top, old, axis, flow):
    """Necessary condition only. Homogeneous strict half-planes can scale to unit slack."""
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix
    normal = axis[:,::-1]*[-1.,1.]
    slope = np.tan(np.deg2rad(14.5))
    planes = [axis[:,:,None]*(sign*normal-slope*axis)[:,None,:] for sign in (-1,1)]
    down = np.zeros_like(planes[0])
    down[:,:,1] = flow
    inv = np.linalg.inv(old[:,1:]-old[:,:1])
    grad = inv.transpose(0,2,1) @ np.stack(planes+[down])
    basis = np.concatenate((-grad.sum(2,keepdims=True),grad),axis=2).reshape(-1,6)
    idx = np.tile((top[:,:,None]*2+np.arange(2)).reshape(-1,6),(3,1))
    ok = np.any(basis!=0,axis=1)
    vals = basis[ok]/np.linalg.norm(basis[ok],axis=1)[:,None]
    matrix = coo_matrix((vals.ravel(),(np.repeat(np.arange(len(vals)),6),idx[ok].ravel())),
                        shape=(len(vals),2*(top.max()+1))).tocsr()
    res = linprog(np.zeros(matrix.shape[1]),A_ub=matrix,b_ub=-np.ones(len(vals)),
                  bounds=(None,None),method='highs')
    return int(res.status)


def cone_releases(v, faces, old, mesh, paid, hit, gain, report):
    """Try the existing path and nearby paid creases without reopening welded seams."""
    import uv_cut_relocation as cut
    base, edges, corners = cut.network(faces, old, paid)
    a,b,c = v[faces].transpose(1,0,2)
    n = np.cross(b-a,c-a)
    n /= np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-30)
    pair = n[corners[:,0]//3]
    angle = np.degrees(np.arccos(np.clip(np.sum(pair[:,0]*pair[:,1],axis=1),-1,1)))
    length = np.linalg.norm(np.diff(v[edges],axis=1)[:,0],axis=1)
    def split(top):
        return (np.diff(top.ravel()[corners],axis=2)!=0).any((1,2))
    opened = split(mesh)
    near = np.unique(faces[np.isin(faces,faces[hit]).any(1)])
    mask = (angle>40) & ~opened & ~split(base) & np.isin(edges,near).any(1)
    report['nearby'] = [dict(edge=list(map(int,edges[j])),mm=float(length[j]*1000),fold=float(angle[j]))
                        for j in np.flatnonzero(mask)]
    yield mesh, gain, None
    for j in np.flatnonzero(mask & (length < gain)):
        top = cut.release(mesh,mesh.ravel()[corners[j,:,0]])
        if np.array_equal(np.flatnonzero(split(top)!=opened),[j]):
            yield top, float(gain-length[j]), list(map(int,edges[j]))


    # Pay for a different crease by closing one edge of the proposed release.
    for k in np.flatnonzero(opened & ~split(base)):
        joined = cut.join(mesh,mesh.ravel()[corners[k]])
        for j in np.flatnonzero(mask & (length < gain+length[k])):
            top = cut.release(joined,joined.ravel()[corners[j,:,0]])
            if set(np.flatnonzero(split(top)!=opened)) == {j,k}:
                yield top, float(gain+length[k]-length[j]), dict(
                    open=list(map(int,edges[j])), close=list(map(int,edges[k])))


def patch_weld(mesh, old, axis, forward, trace, ids, xyz, locate=False):
    """Discover a continuous flat neighbour of the weakest face on the sliding path."""
    runs = trace['runs'] = []
    def solve(patch):
        run = dict(area_floor=.001,tangent=.0005,independent=True,path=[])
        if patch is not None:
            run.update(budget=patch[2],condition_limit=patch[3])
        runs.append(run)
        seed = progressive_weld(mesh,old,axis,forward,run,steps=64,area_floor=.001,
                                tangent=.0005,independent=True,patch=patch)
        for step in run['path']:
            step['weakest_face'] = int(ids[step['weakest']])
        return seed
    seed = solve(None)
    if locate and seed is not None:
        trace['stop'] = 'no collapse'
        return None
    if seed is not None or not runs[0]['path']:
        trace['stop'] = runs[0]['stop']
        return seed
    i = runs[0]['path'][-1]['weakest']
    a,b,c = xyz.transpose(1,0,2)
    normal = np.cross(b-a,c-a)
    normal /= np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-30)
    keys = np.unique(np.column_stack((mesh.ravel(),old.reshape(-1,2))),axis=0,
                     return_inverse=True)[1].reshape(mesh.shape)
    dot = normal@normal[i]
    near = np.flatnonzero((np.isin(keys,keys[i]).sum(1)==2)&(dot>=np.cos(np.deg2rad(3))))
    if not len(near):
        trace['stop'] = 'no coplanar neighbour'
        return None
    pair = np.array([i,near[dot[near].argmax()]])
    ring = np.flatnonzero(np.isin(keys,keys[pair]).any(1))
    trace.update(patch_faces=ids[pair].tolist(),ring_faces=ids[ring].tolist())
    if locate:
        return pair,ring
    for budget,limit in ((0.,0),(.5,0),(.5,8),(.5,32),(.25,64),(0.,128)):
        seed = solve((pair,ring,budget,limit))
        if seed is not None:
            trace['stop'] = 'closed'
            return seed
    trace['stop'] = 'no closure'
    return None


def exchange_weld(v, faces, old, paid, mesh, axis, forward, trace, ids):
    """Find the collapse on the reference move, then restart each exchange from old UV."""
    import uv_cut_relocation as cut
    patch = patch_weld(mesh,old,axis,forward,trace,ids,v[faces],locate=True)
    if patch is None:
        return
    pair,ring = patch
    trace['exchanges'] = []
    for net,top,info in cut.crease_exchange(v,faces,old,paid,ring,trace):
        trace['exchanges'].append(info)
        info['linear_status'] = cone_linear_status(top,old,axis,forward)
        if info['linear_status']==2:
            continue
        info['runs'] = []
        for limit,band in ((8,.0005),(8,0.),(16,.0005)):
            run = dict(condition_limit=limit,budget=.5,tangent=band,path=[])
            info['runs'].append(run)
            seed = progressive_weld(top,old,axis,forward,run,steps=192,area_floor=.001,
                                    tangent=band,independent=True,patch=(pair,ring,.5,limit))
            for step in run['path']:
                step['weakest_face'] = int(ids[step.pop('weakest')])
            if seed is not None:
                yield net,top,seed,(pair,ring,limit),info,run
    trace['stop'] = 'exhausted'


def exchange_valid(old, trial, patch, info):
    pair,ring,limit = patch
    base = old[:,1:]-old[:,:1]
    g = np.linalg.solve(base,trial[:,1:]-trial[:,:1])
    det = np.linalg.det(g)
    weights = np.linalg.det(base)[ring]
    info.update(final_ring=float(np.average(det[ring],weights=weights)),
                final_condition=float(np.linalg.cond(g[pair]).max()),
                final_jump=float(abs(g[pair[0]]-g[pair[1]]).max()))
    return (det.min()>.001 and info['final_ring']>=.5 and
            info['final_condition']<=limit and info['final_jump']<=.08000001)


def sliding_weld(mesh, old, axis, forward, trace, ids):
    """Compare synchronous and sliding paths. Only a fully closed path can seed ARAP."""
    trace['runs'] = []
    for floor, band, free in ((.16,.002,True),(.05,.002,True),(.01,.002,True),
                              (.01,.002,False),(.01,0.,True),(.005,.001,True),(.002,.0005,True),
                              (.001,.0005,True)):
        run = dict(area_floor=floor, tangent=band, independent=free)
        trace['runs'].append(run)
        seed = progressive_weld(mesh,old,axis,forward,run,steps=64 if floor<=.002 else 32,area_floor=floor,
                                tangent=band,independent=free)
        for step in run['path']:
            step['weakest_face'] = int(ids[step.pop('weakest')])
        if seed is not None:
            trace['stop'] = 'closed'
            return seed
    trace['stop'] = 'no closure'
    return None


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
        attempt['trial'] = sleeve_fit(chart['ref'], trial, state['weights'][ids])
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


def elastic_cap_fit(v, f, ids, old, trial, growth, baseline, weights, limit, delta, labels):
    """Relax a connected candidate without splitting tips or reversing forward samples."""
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
        relaxed = local_weld(mesh, trial, 8, True, growth_uv=flow, straighten=strength)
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


def face_frame(points, tri, visible):
    """Fit a shared upright frame from visible +X-facing projected triangles."""
    front = points[:, :, [2, 1]] * [-1., 1.]
    basis = front[:, 1:] - front[:, :1]
    area = np.linalg.det(basis)
    keep = visible & (area > 1e-15)
    if not keep.any():
        raise ValueError('no visible front-facing triangles')
    jac = np.linalg.solve(basis[keep], (tri[:, 1:] - tri[:, :1])[keep])
    theta = np.arctan2(jac[:, 0, 1]-jac[:, 1, 0], jac[:, 0, 0]+jac[:, 1, 1])
    weight = area[keep]
    turn = np.angle(np.sum(weight*np.exp(1j*theta)))
    def error(t):
        return float(np.average(abs(np.angle(np.exp(1j*t), deg=True)), weights=weight))
    c, s = np.cos(turn), np.sin(turn)
    return tri @ np.array([[c, -s], [s, c]]), error(theta), error(theta-turn)


def relax_extremes(tex, corners, weights):
    """Relieve extreme signed areas with a fixed-frame edge displacement cost."""
    from scipy.optimize import minimize
    old = tex[corners]
    scale = np.median(np.linalg.det(old[:, 1:]-old[:, :1])/weights)
    target = weights * scale
    if scale <= 0:
        return old

    def energy(x):
        tri = x.reshape(-1, 2)[corners]
        edges = tri[:, 1:]-tri[:, :1]
        ratio = np.linalg.det(edges)/target
        excess = ratio - np.clip(ratio, .21, 4.8)
        delta = tri-old
        diff = delta-delta.mean(axis=1, keepdims=True)
        grad = diff/target[:, None, None]
        cofactor = (np.roll(tri, -1, axis=1)-np.roll(tri, 1, axis=1))[:, :, ::-1]*[1., -1.]
        grad += (100*excess/target)[:, None, None]*cofactor
        acc = np.zeros_like(tex)
        np.add.at(acc, corners, grad)
        return .5*(np.sum(diff**2/target[:, None, None])+100*excess@excess), acc.ravel()

    result = minimize(energy, tex.ravel(), jac=True, method='L-BFGS-B', options={'maxiter': 80})
    return result.x.reshape(-1, 2)[corners]


def replan_face(v, f, ids, layout, work, blender, limit):
    used, q = manifold_fans(f[ids])
    p = v[used]
    weights = panels.metrics.face_areas3(p, q)
    unit = 1000. if np.abs(v).max() < 10 else 1.
    vis = panels.metrics.visible_faces(v[:, [2, 1, 0]] * [-unit, unit, unit], f)[0][ids]
    exposed = {tuple(e) for e, pair in zip(*panels.metrics.build_edges(q))
               if len(pair) == 2 and vis[pair].all()}
    old = face_frame(p[q], layout[ids], vis)[1]
    path = work / 'face.obj'
    rows, best = [], None
    for axis, order in [('X', [1, 0, 2]), ('Z', [0, 2, 1])]:
        for penalty in (.7, 1.3, 2.):
            cuts = palm_cuts(p[:, order], q, penalty)
            if not cuts:
                continue
            def length(edges):
                return float(sum(np.linalg.norm(p[i]-p[j]) for i,j in sorted(edges))*unit)
            row = dict(axis=axis, penalty=penalty, cut_mm=length(cuts), visible_mm=length(cuts & exposed))
            rows.append(row)
            plan.cut.seam.run_blender_lscm_unwrap(p, q, cuts, str(path), method='MINIMUM_STRETCH', blender=blender)
            _, faces, corners, tex = panels.metrics.load_obj(path)
            if not np.array_equal(faces, q):
                raise ValueError('face unwrap changed face order')
            trial = tex[corners]
            if not panels.acceptable(weights, trial, limit):
                trial = relax_extremes(tex, corners, weights)
                row['relaxed'] = True
            trial, _, err = face_frame(p[q], trial, vis)
            row['error_deg'] = err
            if err > old or not panels.acceptable(weights, trial, limit) or not winding_ok(v, f[ids], trial):
                row['reject'] = True
                continue
            score = row['cut_mm'] + 2*row['visible_mm']
            if best is None or score < best[0]:
                best = score, trial, len(rows)-1
    if best is None:
        raise ValueError('no valid face candidate: ' + str(rows))
    layout[ids] = (best[1]-best[1].mean((0, 1))) * np.sqrt(area(layout[ids])/area(best[1]))
    return dict(accepted=1, before_deg=old, selected=best[2], candidates=rows)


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
                        trial, stats, changed = elastic_cap_fit(
                            v, f, ids, layout[ids], trial, growth, previous, weights[ids], limit, delta, labels[ids])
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
                              detail_regions(v, f, ctx['adjacent'], ctx['parts'], ctx['locked']), limit)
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
        history.append(body_exchange(v, f, layout, labels, weights, edges, adjacent, regions, parts, limit, delta, relocate,
                                     init == 'garment-flow', release=ctx['joint_release'],
                                     budget_summary=ctx['body_exchange_summary']))
    elif multi:
        history.append(multi_arap(v, f, layout, labels, weights, edges, adjacent, regions,
                                  limit=limit, delta=delta, steps=multi, relocate=relocate,
                                  depth=ctx['depth'], init=init, candidate_id=ctx['candidate_id']))
    if ctx['local_slit']:
        history.append(shorten_longest(v, f, layout, labels, ~locked, weights, limit, delta, ctx['arap']))
    for _ in range(ctx['slit_rounds']):
        row = trim_slits(v, f, layout, labels, locked, weights, ctx['work'], ctx['blender'],
                         limit, delta, tail_growth, cap=ctx['scope'] == 'cap')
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


def _build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--blender', default=plan.uv_regen.DEFAULT_BLENDER)
    parser.add_argument('--rounds', type=int, default=16)
    parser.add_argument('--forward-cluster', action='store_true', help='require a common forward rotation during final crown grouping')
    parser.add_argument('--protect-crown',action='store_true',help='try alternative longitudinal cuts with per-sample growth protection')
    parser.add_argument('--face-seed', type=int, help='zero-based face on isolated head shell (+X front, Y up)')
    parser.add_argument('--strand-seed', type=int, help='replan the isolated hair shell containing this zero-based face with --scope crown')
    parser.add_argument('--scope', choices=('body', 'hair', 'sleeve', 'details', 'footwear', 'hands', 'legs', 'torso', 'cap', 'crown', 'face', 'skirt'), default='body')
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
    parser.add_argument('--crown-relocate', type=int, default=0,
                        help='joint and crease-release budget per mode per crown chart with --arap-multi')
    parser.add_argument('--arap-multi', type=int, default=0, help='max best slit welds per chart, body scope, rounds 0')
    parser.add_argument('--elastic-cap', action='store_true', help='guard and relax joined crown charts')
    parser.add_argument('--crease-path', type=int, default=0, help='release 2 to N connected crease edges')
    parser.add_argument('--path-init', choices=('rigid','tutte','slim','safe','safe-area','safe-tail','safe-cone','progressive','sliding','patch','exchange'),
                        help='safe modes retry invalid crease moves with positive ARAP steps, optionally targeting 3D area or p95/p99 (safe-tail), sliding adds area floors and tangential motion to progressive closure, patch protects a coplanar pair and its one-ring, exchange trades two old seam edges for one fold path')
    parser.add_argument('--garment-flow',action='store_true',help='use 5 degree semantic garment cones with --body-exchange')
    parser.add_argument('--body-exchange',type=int,help='global fold exchange trial budget with --arap-multi 1, sigma >= 0.5')
    parser.add_argument('--body-exchange-summary', action='store_true',
                        help='report shortlisted, attempted and untried options per region for --body-exchange')
    parser.add_argument('--joint-release',action='store_true',help='with --garment-flow, close slit groups while releasing 3 to 8 hidden fold edges and forbid chart growth')
    parser.add_argument('--path-candidate',type=int,help='one-based candidate in the deterministic first pass')
    return parser


def _validate_args(parser, args):
    if args.body_exchange_summary and args.body_exchange is None:
        parser.error('--body-exchange-summary requires --body-exchange')
    if args.garment_flow and not args.body_exchange:
        parser.error('--garment-flow requires --body-exchange')
    if args.joint_release and (not args.garment_flow or args.rounds or args.arap_multi != 1):
        parser.error('--joint-release requires --garment-flow, --arap-multi 1 and --rounds 0')
    if args.body_exchange is not None:
        if args.body_exchange<1 or args.arap_multi!=1 or args.crown_relocate or args.path_init or args.crease_path:
            parser.error('--body-exchange requires --arap-multi 1 without crown options')
    if args.path_candidate is not None and (args.path_candidate<1 or args.path_init not in ('progressive','sliding','patch','exchange')
                                             or args.arap_multi!=1 or args.rounds!=0):
        parser.error('--path-candidate requires progressive/sliding/patch/exchange, --arap-multi 1 and --rounds 0')
    if args.path_init and not args.crease_path:
        parser.error('--path-init requires --crease-path')
    if args.crease_path and (not args.crown_relocate or not 2 <= args.crease_path <= 8):
        parser.error('--crease-path requires --crown-relocate and depth 2..8')
    if args.elastic_cap and (args.scope != 'cap' or args.slit_rounds):
        parser.error('--elastic-cap requires --scope cap without slit rounds')
    if (args.scope == 'face') != (args.face_seed is not None):
        parser.error('--scope face requires --face-seed and vice versa')
    if args.forward_cluster and not args.protect_crown:
        parser.error('--forward-cluster requires --protect-crown')
    if args.protect_crown and (args.scope != 'crown' or args.strand_seed is not None):
        parser.error('--protect-crown requires whole crown')
    if args.strand_seed is not None and args.scope != 'crown':
        parser.error('--strand-seed requires --scope crown')
    if args.crown_relocate < 0 or (args.crown_relocate and not args.arap_multi):
        parser.error('--crown-relocate requires --arap-multi and a positive budget')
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
    if args.scope in ('footwear', 'hands', 'legs', 'torso', 'crown', 'face') and (args.pair_nonmanifold or args.slit_rounds or args.recut
                                 or args.long_first or args.boundary_weld or args.stretch_delta is not None):
        parser.error('footwear/hands/legs/torso/crown/face is a standalone re-unwrap')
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


def _load_mesh(parser, args):
    v, uv, f, ft = plan.core.load_obj(str(args.source))
    if not len(f) or any(len(row) != 3 for row in f):
        parser.error('expected triangles')
    f, ft = f.astype(int), ft.astype(int)
    if ft.min() < 0 or ft.max() >= len(uv) or f.min() < 0 or f.max() >= len(v):
        parser.error('incomplete mesh or UV')
    return v, uv, f, ft


def _run_merge(args, mesh):
    v, uv, f, ft = mesh
    with tempfile.TemporaryDirectory(prefix='island_retry_') as tmp:
        return merge(
            v, f, ft, uv, Path(tmp), args.blender, args.rounds, args.limit,
            recut=args.recut, group_size=args.group_size, small_first=args.small_first,
            scope=args.scope, edge_only=args.edge_only,
            pair_nonmanifold=args.pair_nonmanifold, long_first=args.long_first,
            slit_rounds=args.slit_rounds, boundary_weld=args.boundary_weld,
            delta=args.stretch_delta, tail_only=args.tail_slits,
            local_slit=args.local_slit, arap=args.arap, multi=args.arap_multi,
            strand_seed=args.strand_seed, protect_crown=args.protect_crown,
            face_seed=args.face_seed, forward_cluster=args.forward_cluster,
            relocate=args.body_exchange or args.crown_relocate, elastic=args.elastic_cap,
            depth=args.crease_path,
            init=('garment-flow' if args.garment_flow else 'body-exchange' if args.body_exchange else args.path_init),
            candidate_id=args.path_candidate, joint_release=args.joint_release,
            body_exchange_summary=args.body_exchange_summary)


def _no_candidate(args, error):
        # A rejected re-unwrap is evidence, not a crash: keep the candidate ledger on disk.
        args.output.parent.mkdir(exist_ok=True, parents=True)
        plan.write_json(args.report, dict(source=str(args.source), scope=args.scope, failed=True,
                                          error=str(error), candidates=error.rows, limit=args.limit,
                                          strand_seed=args.strand_seed), indent=2)
        print(0, 0, 'NO_CANDIDATE', args.scope, [str(error)])
        return 1


def _summarize_output(args, mesh, packed, decisions):
    v, uv, f, ft = mesh
    texture, indices = np.unique(packed.reshape(-1, 2), axis=0, return_inverse=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    retry.legal.write_uv_obj_preserving(args.source, args.output, v, texture, f, indices.reshape(-1, 3), v, f)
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
    if args.face_seed is not None:
        report['face_seed'] = args.face_seed
    if args.arap_multi:
        if args.crown_relocate:
            report['crown_relocate'] = args.crown_relocate
            if args.crease_path:
                report['crease_path'] = args.crease_path
                if args.path_init:
                    report['path_init'] = args.path_init
                    if args.path_candidate is not None:
                        report['path_candidate'] = args.path_candidate
        if args.body_exchange:
            report['body_exchange'] = args.body_exchange
            report['garment_flow'] = args.garment_flow
            report['joint_release'] = args.joint_release
        report['arap_multi'] = args.arap_multi
        report['arap'] = True
    if args.elastic_cap:
        report['elastic_cap'] = True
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
    return report, verdict


def main():
    parser = _build_parser()
    args = parser.parse_args()
    _validate_args(parser, args)
    mesh = _load_mesh(parser, args)
    try:
        packed, decisions = _run_merge(args, mesh)
    except NoCandidate as error:
        return _no_candidate(args, error)
    report, verdict = _summarize_output(args, mesh, packed, decisions)
    print(len(decisions), sum(row['accepted'] for row in decisions), verdict, report['semantic'], report['reasons'])
    return 0 if verdict in ('OK', 'SEAM_CLEAN') and report['semantic'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
